package io.github.peacockmythos.backup

import android.content.Context
import com.openminis.app.backup.BackupCategory
import com.openminis.app.backup.BackupExporter
import com.openminis.app.data.db.AppDatabase
import com.openminis.app.data.db.ChatDao
import com.openminis.app.data.db.ChatSessionEntity
import com.openminis.app.data.db.MessageEntity
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.mockito.ArgumentMatchers.anyInt
import org.mockito.Mockito
import org.mockito.Mockito.mock
import org.mockito.Mockito.`when`
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipFile

/**
 * #562: a package produced by the real exporter, opened and checked here.
 *
 * The screen change alone proves nothing — the point of the export row is that
 * the file it hands to the share sheet actually contains the chats, the chat's
 * own files and the memory. So this runs [BackupExporter] end to end against a
 * seeded filesDir and a stubbed chat DAO, then opens the resulting `.minisbak`
 * and asserts what is inside it.
 *
 * Only the categories a person would pick before uninstalling are exported
 * (chats, shared files, skills, memory). Providers and environment variables
 * reach into the app's repositories and are not part of this proof.
 *
 * Set PEACOCK_BACKUP_PROOF_DIR to keep the package for inspection; CI does, and
 * uploads it.
 */
class BackupPackageExportTest {

    @get:Rule
    val tmp = TemporaryFolder()

    @Test
    fun `a real package carries the chats, a chat's files and the memory files`() {
        val filesDir = tmp.newFolder("files")

        // --- memory, exactly where the app keeps it
        val memory = File(filesDir, "minis-global/memory").apply { mkdirs() }
        File(memory, "GLOBAL.md").writeText("# GLOBAL\n\nPeacock Mythos memory line.\n")
        File(memory, "2026-12-20.md").writeText("## 2026-12-20\n\n- bought the peacock art\n")

        // --- shared files + a skill
        val shared = File(filesDir, "minis-global/shared").apply { mkdirs() }
        File(shared, "invoice.txt").writeText("shared file body\n")
        val skill = File(filesDir, "minis-global/skills/demo").apply { mkdirs() }
        File(skill, "SKILL.md").writeText("---\nname: demo\n---\n")

        // --- one chat and its own file tree
        val sessionId = "session-proof"
        val chatFiles = File(filesDir, "minis-sessions/$sessionId/workspace").apply { mkdirs() }
        File(chatFiles, "report.txt").writeText("a file the agent made in this chat\n")

        val now = System.currentTimeMillis()
        val session = ChatSessionEntity(
            id = sessionId,
            title = "خطة الطاووس",
            modelId = "test-model",
            createdAt = now - 60_000,
            updatedAt = now - 30_000,
        )
        val message = MessageEntity(
            id = "msg-proof-1",
            sessionId = sessionId,
            role = "user",
            partsJson = """[{"type":"text","text":"مرحبا، اكتب لي خطة"}]""",
            createdAt = now - 50_000,
            sortOrder = 0,
        )

        val dao = mock(ChatDao::class.java)
        val db = mock(AppDatabase::class.java)
        runBlocking {
            `when`(dao.listSessions()).thenReturn(listOf(session))
            `when`(dao.loadMessages(sessionId)).thenReturn(listOf(message))
            `when`(dao.listCompactMarkers(sessionId)).thenReturn(emptyList())
            `when`(dao.listFolders()).thenReturn(emptyList())
        }
        `when`(db.chatDao()).thenReturn(dao)

        val context = mock(Context::class.java)
        `when`(context.filesDir).thenReturn(filesDir)
        `when`(context.getString(anyInt())).thenReturn("working")
        `when`(context.packageName).thenReturn("io.github.peacockmythos.app")

        val summary = runBlocking {
            BackupExporter(context, db).export(
                BackupExporter.Options(
                    categories = setOf(
                        BackupCategory.CHATS,
                        BackupCategory.SHARED_FILES,
                        BackupCategory.SKILLS,
                        BackupCategory.MEMORY,
                    ),
                    chatFiles = true,
                    includeCredentials = false,
                )
            )
        }

        val pkg = summary.packageFile
        assertTrue("the exporter must produce a package", pkg.isFile && pkg.length() > 0)

        val entries = mutableListOf<String>()
        ZipFile(pkg).use { zip ->
            val names = zip.entries().toList().map { it.name }
            entries += names
            println("=== package ${pkg.name} (${pkg.length()} bytes) sha256=${sha256(pkg)}")
            names.sorted().forEach { name ->
                val size = zip.getEntry(name)?.size ?: 0
                println("  $name ($size bytes)")
            }

            val sessionsJsonl = zip.getInputStream(zip.getEntry("data/sessions.jsonl"))
                .bufferedReader().readText()
            val messagesJsonl = zip.getInputStream(zip.getEntry("data/messages.jsonl"))
                .bufferedReader().readText()
            val globalMd = zip.getInputStream(zip.getEntry("data/memory/GLOBAL.md"))
                .bufferedReader().readText()
            val fileIndex = zip.getInputStream(zip.getEntry("files.index.jsonl"))
                .bufferedReader().readText()

            println("--- data/sessions.jsonl")
            println(sessionsJsonl.trim())
            println("--- data/messages.jsonl")
            println(messagesJsonl.trim())
            println("--- files.index.jsonl (chat tree)")
            println(fileIndex.lines().filter { it.contains(sessionId) }.joinToString("\n"))

            assertTrue("the chat row must be in the package", sessionsJsonl.contains(sessionId))
            assertTrue("the chat title must survive", sessionsJsonl.contains("خطة الطاووس"))
            assertTrue("the message text must survive", messagesJsonl.contains("مرحبا"))
            assertTrue("the chat's own file must be listed", fileIndex.contains("report.txt"))
            assertTrue("the memory file must be in the package", globalMd.contains("Peacock Mythos memory line"))
            assertTrue(
                "the memory file must be listed too",
                entries.any { it == "data/memory/GLOBAL.md" },
            )
            assertTrue(
                "the chat's file bytes must be in the blob store",
                entries.any { it.startsWith("blobs/") },
            )
            assertTrue("the manifest must be there", entries.contains("manifest.json"))
        }

        System.getenv("PEACOCK_BACKUP_PROOF_DIR")?.let { dir ->
            val out = File(dir).apply { mkdirs() }
            pkg.copyTo(File(out, pkg.name), overwrite = true)
            println("proof copy written to ${File(out, pkg.name).absolutePath}")
        }
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}

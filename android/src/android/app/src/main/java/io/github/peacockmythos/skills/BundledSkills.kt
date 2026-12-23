package io.github.peacockmythos.skills

import android.content.Context
import com.openminis.app.data.repository.SkillRepository

/** App-managed instructions remain readable and can still be disabled. */
object BundledSkills {
    const val CREATOR_VERSION = "2.1.0"

    /** One app-managed skill: registry id, asset path, content revision. */
    data class Bundled(val id: String, val asset: String, val version: String)

    // Peacock Mythos: the Muse-like tool skills ship with the app so the
    // model finds search, email, laptop control, documents, GitHub,
    // Facebook/WhatsApp and phone notifications without the user
    // installing anything. Their commands live in the sandbox image
    // (assets/default_mount/usr/local/bin/peacock-*); account sign-in is
    // always the user's own tap, never a token pasted in chat, and every
    // send/post/push waits for the user's approval.
    val ALL: List<Bundled> = listOf(
        Bundled("skill-creator", "peacock_mythos/skill-creator.md", CREATOR_VERSION),
        Bundled("peacock-search", "peacock_mythos/peacock-search.md", "1.0.0"),
        Bundled("peacock-mail", "peacock_mythos/peacock-mail.md", "2.0.0"),
        Bundled("peacock-laptop", "peacock_mythos/peacock-laptop.md", "2.0.0"),
        Bundled("documents", "peacock_mythos/documents.md", "1.0.0"),
        Bundled("peacock-github", "peacock_mythos/peacock-github.md", "2.0.0"),
        Bundled("peacock-social", "peacock_mythos/peacock-social.md", "2.0.0"),
        Bundled("peacock-notifications", "peacock_mythos/peacock-notifications.md", "1.0.0"),
        Bundled("peacock-ecosystem", "peacock_mythos/peacock-ecosystem.md", "1.0.0"),
    )

    fun read(context: Context, bundled: Bundled): String =
        context.assets.open(bundled.asset).bufferedReader().use { it.readText() }

    fun creator(context: Context): String = read(context, ALL.first())

    fun canEdit(source: String): Boolean = source != "bundled"

    /** Preserve user-owned names and all installed state when refreshing bundled text. */
    fun update(
        current: SkillRepository.Skill,
        bundled: Bundled,
        description: String,
        body: String,
        now: Long,
    ): SkillRepository.Skill? {
        if (!current.isReadOnly || current.version >= bundled.version) return null
        return current.copy(
            description = description,
            version = bundled.version,
            body = body,
            updatedAt = now,
        )
    }

    fun creatorUpdate(
        current: SkillRepository.Skill,
        description: String,
        body: String,
        now: Long,
    ): SkillRepository.Skill? = update(current, ALL.first(), description, body, now)
}

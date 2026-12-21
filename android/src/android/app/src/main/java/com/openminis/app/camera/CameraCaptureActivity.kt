package com.openminis.app.camera

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.openminis.app.logging.AppLogger
import com.openminis.app.service.SessionActivityTracker
import kotlinx.coroutines.CompletableDeferred
import java.io.File
import java.util.concurrent.atomic.AtomicReference

/** Outcome of one agent-initiated capture: a Linux path, or why there isn't one. */
data class CameraCaptureResult(val linuxPath: String?, val error: String?)

/**
 * Hand-off between [com.openminis.app.tools.CameraTool], which runs inside the
 * agent loop, and [CameraCaptureActivity], which owns the camera UI.
 *
 * The tool parks a [CompletableDeferred] here and launches the activity; the
 * activity completes it with the saved photo's path (or an error) and finishes.
 * `AtomicReference.compareAndSet` keeps two captures from racing — a second
 * call while the camera is open is refused instead of silently stealing the
 * first one's result.
 */
object CameraCaptureBridge {
    private val inFlight = AtomicReference<CompletableDeferred<CameraCaptureResult>?>(null)

    /** Claim the single capture slot. Null when a capture is already open. */
    fun begin(): CompletableDeferred<CameraCaptureResult>? {
        val deferred = CompletableDeferred<CameraCaptureResult>()
        return if (inFlight.compareAndSet(null, deferred)) deferred else null
    }

    fun current(): CompletableDeferred<CameraCaptureResult>? = inFlight.get()

    /** Complete the open capture, if any. Safe to call twice. */
    fun finish(result: CameraCaptureResult) {
        inFlight.getAndSet(null)?.complete(result)
    }
}

/**
 * Takes one photo on the agent's behalf and drops it into the chat session's
 * `/var/minis/attachments`, so the agent can look at it with `read_image`.
 *
 * Why an Activity and not a background service: since Android 9 a background
 * app cannot open the camera at all, and since Android 10 it cannot start an
 * Activity from the background either. The capture therefore happens while
 * the user is in the app, exactly like the composer's "Take Photo" entry —
 * the difference is who asks for it.
 *
 * The activity is invisible itself (translucent, no UI): it asks for the
 * camera permission if it is missing, hands off to the system camera app with
 * a FileProvider output URI, then copies the JPEG into the session and closes.
 * Staging goes to `filesDir/camera-photos` rather than cache, because some
 * MIUI builds clear the cache while the camera Activity is in flight and the
 * output URI then points at nothing (the composer path learned this the hard
 * way — see file_provider_paths.xml).
 */
class CameraCaptureActivity : ComponentActivity() {

    companion object {
        private const val TAG = "CameraCapture"
        const val EXTRA_SESSION_ID = "session_id"
        private const val STAGING_DIR = "camera-photos"

        /**
         * Survives an activity recreation (rotation, low memory) while the
         * camera app is in front, so the returning result still finds its file.
         */
        @Volatile
        private var stagedFile: File? = null
    }

    private val cameraLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
            onCameraReturned()
        }

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                openCamera()
            } else {
                finishWith(CameraCaptureResult(null, "camera permission was denied"))
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Launched by something other than the tool (a stale task, a debug
        // tap): there is nobody waiting for a result, so don't open the camera.
        if (CameraCaptureBridge.current() == null) {
            finish()
            return
        }
        // A recreation re-delivers the camera result on its own; only a fresh
        // start launches the camera.
        if (stagedFile != null) return
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        if (granted) openCamera() else permissionLauncher.launch(Manifest.permission.CAMERA)
    }

    private fun openCamera() {
        val file = try {
            val dir = File(filesDir, STAGING_DIR).apply { mkdirs() }
            File(dir, "agent-${System.currentTimeMillis()}.jpg").apply { createNewFile() }
        } catch (e: Exception) {
            AppLogger.warning(TAG, "could not stage a capture file: ${e.message}")
            finishWith(CameraCaptureResult(null, "could not prepare a file for the photo"))
            return
        }
        val uri: Uri = try {
            FileProvider.getUriForFile(this, "$packageName.fileprovider", file)
        } catch (e: Exception) {
            AppLogger.warning(TAG, "no FileProvider URI for the capture: ${e.message}")
            file.delete()
            finishWith(CameraCaptureResult(null, "could not prepare a file for the photo"))
            return
        }
        stagedFile = file
        // Keep the floating status capsule off the viewfinder; the composer's
        // camera path does the same and clears it in its result callback.
        SessionActivityTracker.setCameraSuppressActive(true)
        val intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE).apply {
            putExtra(MediaStore.EXTRA_OUTPUT, uri)
            addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        val launched = runCatching { cameraLauncher.launch(intent) }.isSuccess
        if (!launched) {
            SessionActivityTracker.setCameraSuppressActive(false)
            stagedFile = null
            file.delete()
            finishWith(CameraCaptureResult(null, "no camera app answered on this device"))
        }
    }

    private fun onCameraReturned() {
        SessionActivityTracker.setCameraSuppressActive(false)
        val file = stagedFile
        stagedFile = null
        if (file == null || !file.exists() || file.length() == 0L) {
            file?.delete()
            finishWith(CameraCaptureResult(null, "the camera returned no photo"))
            return
        }
        val sessionId = intent?.getStringExtra(EXTRA_SESSION_ID)
        if (sessionId.isNullOrBlank()) {
            file.delete()
            finishWith(CameraCaptureResult(null, "no chat session to save the photo into"))
            return
        }
        val destDir = File(filesDir, "minis-sessions/$sessionId/attachments").apply { mkdirs() }
        val name = "photo-${System.currentTimeMillis()}.jpg"
        val dest = File(destDir, name)
        val saved = runCatching {
            file.copyTo(dest, overwrite = true)
            file.delete()
        }.isSuccess
        if (!saved) {
            AppLogger.warning(TAG, "could not move the capture into the session: ${dest.absolutePath}")
            finishWith(CameraCaptureResult(null, "could not save the photo into the workspace"))
            return
        }
        AppLogger.info(TAG, "captured ${dest.length()} bytes into $name")
        finishWith(CameraCaptureResult("/var/minis/attachments/$name", null))
    }

    private fun finishWith(result: CameraCaptureResult) {
        CameraCaptureBridge.finish(result)
        finish()
    }

    override fun onDestroy() {
        super.onDestroy()
        // Back press, a kill, or any exit that never produced a result: release
        // the waiting tool instead of letting it sit until its timeout.
        if (isFinishing) {
            SessionActivityTracker.setCameraSuppressActive(false)
            CameraCaptureBridge.finish(CameraCaptureResult(null, "the capture was cancelled"))
        }
    }
}

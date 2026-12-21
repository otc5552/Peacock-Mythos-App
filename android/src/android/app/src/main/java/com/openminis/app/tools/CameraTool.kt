package com.openminis.app.tools

import android.content.Context
import android.content.Intent
import com.openminis.app.camera.CameraCaptureActivity
import com.openminis.app.camera.CameraCaptureBridge
import com.openminis.app.camera.CameraCaptureResult
import com.openminis.app.data.model.AgentToolDefinition
import com.openminis.app.data.model.AgentToolParam
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

/**
 * `camera_capture` — the agent takes a photo itself instead of asking the user
 * to shoot one, save it, and hand it back.
 *
 * The camera UI has to be in front (Android forbids a background app opening
 * the camera), so this opens the system camera through
 * [CameraCaptureActivity], waits for the shot, and returns the path the photo
 * landed on inside the session's `/var/minis/attachments`. The agent then
 * reads it with `read_image` like any other image.
 */
object CameraTool {
    const val NAME = "camera_capture"

    /** Long enough for a person to frame a shot, short enough not to wedge a turn. */
    private const val CAPTURE_TIMEOUT_MS = 180_000L

    fun definition(): AgentToolDefinition = AgentToolDefinition(
        name = NAME,
        description = "Open the phone's camera and take one photo, then return the path it was saved to in the workspace. " +
            "Use this when the user asks you to look at something in front of them — a paper, a whiteboard, a screen, a product, a receipt — " +
            "instead of asking them to take the photo, find it in the gallery and attach it. " +
            "The camera opens on the phone for the user to frame and shoot; the call returns once the photo is saved, or with a clear error if they cancel, " +
            "deny the camera permission, or the phone is locked. " +
            "After a successful capture, call read_image on the returned path to actually look at it.",
        parameters = mapOf(
            "tool_title" to AgentToolParam("string", "A concise 5-10 word summary of what this tool call does, shown to the user (e.g. 'Photograph the receipt', 'Scan the whiteboard'). Use the same language as the user."),
            "reason" to AgentToolParam("string", "Optional. One short sentence, shown to the user before the camera opens, saying what you are photographing and why."),
        ),
        required = listOf("tool_title"),
        propertyOrdering = listOf("tool_title", "reason"),
    )

    suspend fun execute(
        argsJson: String,
        sessionId: String?,
        context: Context?,
    ): ToolExecutionResult {
        val toolTitle = runCatching {
            JSONObject(argsJson).optString("tool_title", NAME)
        }.getOrDefault(NAME)

        if (context == null) {
            return ToolExecutionResult(
                "Error: camera_capture needs the app context and did not get one",
                false,
                toolTitle = toolTitle,
            )
        }
        if (sessionId.isNullOrBlank()) {
            return ToolExecutionResult(
                "Error: camera_capture needs an active chat session to save the photo into",
                false,
                toolTitle = toolTitle,
            )
        }

        val deferred = CameraCaptureBridge.begin()
            ?: return ToolExecutionResult(
                "Error: a camera capture is already open. Wait for it to finish before taking another photo.",
                false,
                toolTitle = toolTitle,
            )

        val intent = Intent(context, CameraCaptureActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            putExtra(CameraCaptureActivity.EXTRA_SESSION_ID, sessionId)
        }
        val started = runCatching { context.startActivity(intent) }.isSuccess
        if (!started) {
            CameraCaptureBridge.finish(CameraCaptureResult(null, "the camera screen could not be opened"))
            return ToolExecutionResult(
                "Error: could not open the camera. Android blocks an app from starting a screen while it is in the background — " +
                    "ask the user to open Peacock Mythos and try again.",
                false,
                toolTitle = toolTitle,
            )
        }

        val result = withTimeoutOrNull(CAPTURE_TIMEOUT_MS) { deferred.await() }
            ?: run {
                // The camera may still be open; release the slot so a later
                // call isn't refused, and tell the model plainly.
                CameraCaptureBridge.finish(CameraCaptureResult(null, "the capture timed out"))
                CameraCaptureResult(null, "no photo came back within 3 minutes")
            }

        val path = result.linuxPath
        return if (path != null) {
            ToolExecutionResult(
                "Photo captured and saved to $path. Call read_image with that path to look at it.",
                true,
                toolTitle = toolTitle,
                imageLinuxPath = path,
            )
        } else {
            ToolExecutionResult(
                "Error: no photo was taken — ${result.error ?: "the camera returned nothing"}",
                false,
                toolTitle = toolTitle,
            )
        }
    }
}

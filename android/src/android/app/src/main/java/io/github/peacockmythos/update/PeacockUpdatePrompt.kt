package io.github.peacockmythos.update

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.widget.Toast
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.lifecycleScope
import com.openminis.app.data.UpdateChecker
import kotlinx.coroutines.launch

/**
 * Peacock Mythos in-app updates: on launch, check the GitHub releases of
 * otc5552/Peacock-Mythos-App. If a newer APK exists, offer it; one tap
 * downloads it and hands it to the system installer. Android always asks
 * the user to confirm the install itself, and the new APK must carry the
 * same signing key as the installed one, otherwise Android refuses the
 * upgrade and the old app has to be removed first.
 */
object PeacockUpdatePrompt {
    private const val PREFS = "peacock_updates"
    private const val KEY_DISMISSED_TAG = "dismissed_tag"
    private const val KEY_DISMISSED_AT = "dismissed_at"
    private const val DISMISS_MS = 24L * 60 * 60 * 1000

    fun checkOnLaunch(activity: Activity) {
        val owner = activity as? LifecycleOwner ?: return
        owner.lifecycleScope.launch {
            val result = runCatching { UpdateChecker.check() }.getOrNull()
            if (result !is UpdateChecker.CheckResult.UpdateAvailable) return@launch
            val prefs = activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val dismissedTag = prefs.getString(KEY_DISMISSED_TAG, null)
            val dismissedAt = prefs.getLong(KEY_DISMISSED_AT, 0L)
            if (dismissedTag == result.tagName &&
                System.currentTimeMillis() - dismissedAt < DISMISS_MS
            ) return@launch
            if (activity.isFinishing || activity.isDestroyed) return@launch
            val sizeMb = if (result.apkSizeBytes > 0) {
                " (%.0f MB)".format(result.apkSizeBytes / 1_000_000.0)
            } else ""
            AlertDialog.Builder(activity)
                .setTitle("تحديث جديد متاح")
                .setMessage(
                    "نسخة Peacock Mythos ${result.versionName} جاهزة$sizeMb.\n" +
                        "اضغط تحديث وسيتم تنزيلها ثم فتح مثبت النظام للتأكيد."
                )
                .setPositiveButton("تحديث الآن") { _, _ -> downloadAndInstall(activity, result) }
                .setNegativeButton("لاحقًا") { _, _ ->
                    prefs.edit()
                        .putString(KEY_DISMISSED_TAG, result.tagName)
                        .putLong(KEY_DISMISSED_AT, System.currentTimeMillis())
                        .apply()
                }
                .show()
        }
    }

    private fun downloadAndInstall(
        activity: Activity,
        update: UpdateChecker.CheckResult.UpdateAvailable,
    ) {
        val owner = activity as? LifecycleOwner ?: return
        val progress = AlertDialog.Builder(activity)
            .setTitle("جاري تنزيل التحديث")
            .setMessage("0%")
            .setCancelable(false)
            .show()
        owner.lifecycleScope.launch {
            val result = UpdateChecker.download(activity, update.apkUrl, update.versionName) { f ->
                activity.runOnUiThread { progress.setMessage("${(f * 100).toInt()}%") }
            }
            progress.dismiss()
            when (result) {
                is UpdateChecker.DownloadResult.Success -> {
                    if (UpdateChecker.canInstall(activity)) {
                        if (!UpdateChecker.installApk(activity, result.file)) {
                            Toast.makeText(activity, "تعذر فتح المثبت", Toast.LENGTH_LONG).show()
                        }
                    } else {
                        Toast.makeText(
                            activity,
                            "اسمح بتثبيت التطبيقات من Peacock Mythos ثم ارجع للتطبيق",
                            Toast.LENGTH_LONG,
                        ).show()
                        UpdateChecker.openInstallPermissionSettings(activity)
                    }
                }
                is UpdateChecker.DownloadResult.Error ->
                    Toast.makeText(activity, "فشل التنزيل: ${result.message}", Toast.LENGTH_LONG).show()
            }
        }
    }
}

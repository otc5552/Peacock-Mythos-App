package com.openminis.app

import android.app.Application
import coil.ImageLoader
import coil.ImageLoaderFactory
import com.openminis.app.browser.BrowserTabPool
import com.openminis.app.data.MountedFoldersStore
import com.openminis.app.data.db.AppDatabase
import com.openminis.app.data.db.DatabaseVersionGuard
import com.openminis.app.data.repository.BackgroundSettingsRepository
import com.openminis.app.data.repository.ChatRepository
import com.openminis.app.data.repository.EnvVarRepository
import com.openminis.app.data.repository.MCPRepository
import com.openminis.app.data.repository.MemoryRepository
import com.openminis.app.data.repository.ProviderRepository
import com.openminis.app.data.repository.SkillRepository
import com.openminis.app.data.repository.WebAppShortcutRepository
import com.openminis.app.network.NetworkMonitor
import com.openminis.app.notification.BackgroundTaskNotifier
import com.openminis.app.ui.MinisImageFetcher
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Peacock Mythos frontend-only build.
 *
 * The phone app is only a window: the model, personality, memory,
 * ecosystem and tools all live in Peacock Bridge on the laptop.
 * Nothing heavy is initialised here on purpose.
 *
 * The legacy members below are declared but never initialised, purely so
 * the retired local-tool code still compiles; R8 then removes that code
 * from the published APK because nothing reachable references it.
 * [subsystemsInitialized] stays false forever, so every null-safe view
 * returns null and no caller can touch an unassigned lateinit.
 */
class MinisApp : Application(), ImageLoaderFactory {

    @Volatile
    var subsystemsInitialized: Boolean = false
        private set

    @Volatile
    var dbVersionDecision: DatabaseVersionGuard.Decision =
        DatabaseVersionGuard.Decision.PROCEED
        private set

    val chatRepositoryOrNull: ChatRepository?
        get() = if (subsystemsInitialized) chatRepository else null

    val providerRepositoryOrNull: ProviderRepository?
        get() = if (subsystemsInitialized) providerRepository else null

    fun subsystemsReady(): Boolean = subsystemsInitialized

    lateinit var database: AppDatabase
        private set
    lateinit var chatRepository: ChatRepository
        private set
    lateinit var providerRepository: ProviderRepository
        private set
    lateinit var envVarRepository: EnvVarRepository
        private set
    lateinit var skillRepository: SkillRepository
        private set
    lateinit var mcpRepository: MCPRepository
        private set
    lateinit var memoryRepository: MemoryRepository
        private set
    lateinit var webAppShortcutRepository: WebAppShortcutRepository
        private set
    lateinit var backgroundSettingsRepository: BackgroundSettingsRepository
        private set
    lateinit var backgroundTaskNotifier: BackgroundTaskNotifier
        private set
    lateinit var mountedFoldersStore: MountedFoldersStore
        private set

    fun isAppForeground(): Boolean = true

    private val _isAppForegroundFlow = MutableStateFlow(true)
    val isAppForegroundFlow: StateFlow<Boolean>
        get() = _isAppForegroundFlow

    val networkMonitor: NetworkMonitor = NetworkMonitor()

    val sharedBrowserTabPool: BrowserTabPool by lazy {
        BrowserTabPool(this).also { it.setSession("minis-browser-use") }
    }

    override fun newImageLoader(): ImageLoader =
        ImageLoader.Builder(this)
            .components {
                add(MinisImageFetcher.Factory())
                add(MinisImageFetcher.UriFactory())
                add(MinisImageFetcher.MtimeKeyer())
                add(MinisImageFetcher.StringMtimeKeyer())
            }
            .build()
}

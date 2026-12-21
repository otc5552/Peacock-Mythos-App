package com.openminis.app.sandbox

/**
 * Peacock Mythos: whether this build carries a Linux runtime on the phone.
 *
 * It does not. The APK no longer ships the Alpine image or proot; the phone is a client and
 * everything that needs a shell, a file system or a package runs on the paired laptop over the
 * bridge (see [com.openminis.app.tools.LaptopTools]). Tools that would run inside a local sandbox
 * are therefore not offered to the model at all, rather than offered and then failing.
 *
 * Flip this to true only together with the rootfs asset and scripts/android/build-natives.sh.
 */
object LocalRuntime {
    const val BUNDLED = false
}

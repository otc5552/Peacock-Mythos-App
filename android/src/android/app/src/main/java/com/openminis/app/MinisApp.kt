package com.openminis.app

import android.app.Application

/**
 * Peacock Mythos frontend-only build.
 *
 * The phone app is only a window: the model, personality, memory,
 * ecosystem and tools all live in Peacock Bridge on the laptop.
 * Nothing heavy is initialised here on purpose.
 */
class MinisApp : Application()

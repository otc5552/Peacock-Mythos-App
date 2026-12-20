package io.github.peacockmythos.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import kotlin.math.cos
import kotlin.math.sin

/** Peacock: animated peacock feather fan, drawn in Compose (no asset needed). */
@Composable
fun PeacockAnimated(modifier: Modifier = Modifier) {
    val transition = rememberInfiniteTransition(label = "peacock")
    val sway by transition.animateFloat(
        initialValue = -6f, targetValue = 6f,
        animationSpec = infiniteRepeatable(tween(1600, easing = LinearEasing), RepeatMode.Reverse),
        label = "sway",
    )
    val pulse by transition.animateFloat(
        initialValue = 0.92f, targetValue = 1.05f,
        animationSpec = infiniteRepeatable(tween(1200, easing = LinearEasing), RepeatMode.Reverse),
        label = "pulse",
    )
    Canvas(modifier = modifier) {
        val cx = size.width / 2f
        val cy = size.height * 0.88f
        val len = size.minDimension * 0.42f * pulse
        val colors = listOf(
            Color(0xFF0E7C86), Color(0xFF1299A8), Color(0xFF1B6FB8),
            Color(0xFF1E9E6A), Color(0xFF1B6FB8), Color(0xFF1299A8), Color(0xFF0E7C86),
        )
        rotate(sway, pivot = Offset(cx, cy)) {
            for (i in -3..3) {
                val angle = Math.toRadians((i * 22 - 90).toDouble())
                val tip = Offset(cx + (len * cos(angle)).toFloat(), cy + (len * sin(angle)).toFloat())
                drawLine(colors[i + 3], Offset(cx, cy), tip, strokeWidth = size.minDimension * 0.018f)
                // feather eye: layered ellipses
                val eye = Size(size.minDimension * 0.16f, size.minDimension * 0.24f)
                drawOval(Color(0xFF1E9E6A), topLeft = Offset(tip.x - eye.width / 2, tip.y - eye.height / 2), size = eye)
                drawOval(Color(0xFF1466B8), topLeft = Offset(tip.x - eye.width * 0.32f, tip.y - eye.height * 0.34f), size = Size(eye.width * 0.64f, eye.height * 0.68f))
                drawOval(Color(0xFF7B2CBF), topLeft = Offset(tip.x - eye.width * 0.16f, tip.y - eye.height * 0.2f), size = Size(eye.width * 0.32f, eye.height * 0.4f))
                drawOval(Color(0xFFF2C14E), topLeft = Offset(tip.x - eye.width * 0.07f, tip.y - eye.height * 0.1f), size = Size(eye.width * 0.14f, eye.height * 0.2f))
            }
            // body
            drawOval(Color(0xFF1466B8), topLeft = Offset(cx - size.minDimension * 0.09f, cy - size.minDimension * 0.22f), size = Size(size.minDimension * 0.18f, size.minDimension * 0.26f))
            drawCircle(Color(0xFF1B6FB8), radius = size.minDimension * 0.055f, center = Offset(cx, cy - size.minDimension * 0.27f))
            drawCircle(Color.White, radius = size.minDimension * 0.012f, center = Offset(cx + size.minDimension * 0.02f, cy - size.minDimension * 0.285f))
            // crest
            for (i in -1..1) {
                val a = Math.toRadians((i * 25 - 90).toDouble())
                val start = Offset(cx, cy - size.minDimension * 0.32f)
                val end = Offset(start.x + (size.minDimension * 0.07f * cos(a)).toFloat(), start.y + (size.minDimension * 0.07f * sin(a)).toFloat())
                drawLine(Color(0xFF1299A8), start, end, strokeWidth = size.minDimension * 0.01f)
                drawCircle(Color(0xFFF2C14E), radius = size.minDimension * 0.018f, center = end)
            }
        }
    }
}

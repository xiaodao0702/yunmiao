package com.omoai.simpleuvcstreamer.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.View
import androidx.core.content.ContextCompat
import com.omoai.simpleuvcstreamer.R
import com.omoai.simpleuvcstreamer.faceosc.FaceOscProtocol
import java.util.Locale

/**
 * Compact live read-out of the 45 Babble mouth blendshapes:
 * `name | progress bar | value (0.00–1.00)`.
 *
 * Drawn directly on one Canvas instead of a 45-row view hierarchy, so it can be
 * refreshed at ~10 Hz without layout traffic.
 */
class FaceParamView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : View(context, attrs) {

    private val density = resources.displayMetrics.density
    private val rowHeight = 19f * density
    private val nameWidth = 118f * density
    private val valueWidth = 40f * density
    private val barHeight = 6f * density
    private val corner = 3f * density

    private val namePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.text_secondary)
        textSize = 10f * density
        typeface = Typeface.MONOSPACE
    }

    private val valuePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.text_primary)
        textSize = 10f * density
        typeface = Typeface.MONOSPACE
        textAlign = Paint.Align.RIGHT
    }

    private val barBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.panel_stroke)
    }

    private val barFgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.signal)
    }

    private val names = FaceOscProtocol.BABBLE_PARAM_NAMES
    private val values = FloatArray(names.size)
    private val valueText = Array(names.size) { "0.00" }

    fun setValues(v: FloatArray) {
        var changed = false
        val count = minOf(v.size, names.size)
        for (i in 0 until count) {
            val nv = if (v[i].isNaN()) 0f else v[i].coerceIn(0f, 1f)
            if (kotlin.math.abs(nv - values[i]) > 0.005f) {
                values[i] = nv
                valueText[i] = String.format(Locale.US, "%.2f", nv)
                changed = true
            }
        }
        if (changed) invalidate()
    }

    fun clearValues() {
        java.util.Arrays.fill(values, 0f)
        for (i in names.indices) valueText[i] = "0.00"
        invalidate()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        val height = (paddingTop + paddingBottom + rowHeight * names.size).toInt()
        setMeasuredDimension(width, resolveSize(height, heightMeasureSpec))
    }

    override fun onDraw(canvas: Canvas) {
        val width = width.toFloat()
        val barLeft = paddingLeft + nameWidth
        val barRight = width - paddingRight - valueWidth
        val barWidth = (barRight - barLeft).coerceAtLeast(1f)
        val baselineShift = namePaint.textSize * 0.35f

        for (i in names.indices) {
            val top = paddingTop + i * rowHeight
            val cy = top + rowHeight / 2f
            val baseline = cy + baselineShift

            canvas.drawText(names[i], paddingLeft.toFloat(), baseline, namePaint)

            val barTop = cy - barHeight / 2f
            canvas.drawRoundRect(barLeft, barTop, barRight, barTop + barHeight, corner, corner, barBgPaint)
            val value = values[i]
            if (value > 0f) {
                canvas.drawRoundRect(
                    barLeft,
                    barTop,
                    barLeft + barWidth * value,
                    barTop + barHeight,
                    corner,
                    corner,
                    barFgPaint,
                )
            }
            canvas.drawText(valueText[i], width - paddingRight, baseline, valuePaint)
        }
    }
}

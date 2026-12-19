package com.omoai.simpleuvcstreamer.faceosc

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import android.content.Context
import com.omoai.simpleuvcstreamer.util.FileLogger
import java.nio.FloatBuffer
import java.util.Collections

/**
 * Project Babble face model (EfficientNetV2-B0, ONNX, "EFFB0E11BS128V7.5"):
 *  - input : [1, 1, 224, 224] float32 grayscale, value / 255
 *  - output: [1, 45] mouth blendshapes (0..1)
 *
 * Input layout / shape are read from the model itself so a re-exported model
 * with different dims still works.
 *
 * Model license: Babble Software Distribution License 1.0 (non-commercial,
 * copyleft) — see assets/babble/LICENSE.babble.md and NOTICE.md.
 */
class BabbleFaceModel(context: Context) : AutoCloseable {

    private val env: OrtEnvironment = OrtEnvironment.getEnvironment()
    private val session: OrtSession
    private val inputName: String
    private val outputName: String

    private val nchw: Boolean
    val inputChannels: Int
    val inputHeight: Int
    val inputWidth: Int
    val outputLength: Int

    init {
        val bytes = context.assets.open(ASSET_PATH).use { it.readBytes() }
        val opts = OrtSession.SessionOptions().apply {
            setIntraOpNumThreads(2)
            setInterOpNumThreads(1)
            setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
        }
        session = env.createSession(bytes, opts)
        inputName = session.inputNames.first()
        outputName = session.outputNames.first()
        val inInfo = (session.inputInfo[inputName]?.info as? TensorInfo)
        val outInfo = (session.outputInfo[outputName]?.info as? TensorInfo)
        val rawShape = inInfo?.shape ?: DEFAULT_SHAPE

        var nchwLayout = true
        var channels = 1
        var height = 224
        var width = 224
        if (rawShape.size == 4) {
            val d1 = rawShape[1].toInt()
            val d2 = rawShape[2].toInt()
            val d3 = rawShape[3].toInt()
            nchwLayout = !(d3 in 1..3 && d1 > 4)
            if (nchwLayout) {
                channels = if (d1 in 1..3) d1 else 1
                height = if (d2 > 0) d2 else 224
                width = if (d3 > 0) d3 else 224
            } else {
                height = if (d1 > 0) d1 else 224
                width = if (d2 > 0) d2 else 224
                channels = if (d3 in 1..3) d3 else 1
            }
        }
        nchw = nchwLayout
        inputChannels = channels
        inputHeight = height
        inputWidth = width
        outputLength = outInfo?.shape?.lastOrNull()?.let { if (it > 0) it.toInt() else 45 } ?: 45
        FileLogger.log(
            "FaceOsc: model loaded input=$inputName out=$outputName " +
                "shape=${rawShape.toList()} nchw=$nchw ${channels}x${height}x${width} out=$outputLength"
        )
    }

    /**
     * @param gray luma values 0..1 in row-major order (inputHeight * inputWidth).
     * @return tensor buffer in the layout the model expects (CHW or HWC).
     */
    fun buildInput(gray: FloatArray): FloatArray {
        val plane = inputHeight * inputWidth
        val out = FloatArray(inputChannels * plane)
        if (nchw) {
            for (c in 0 until inputChannels) {
                System.arraycopy(gray, 0, out, c * plane, plane)
            }
        } else {
            for (i in 0 until plane) {
                val v = gray[i]
                for (c in 0 until inputChannels) {
                    out[i * inputChannels + c] = v
                }
            }
        }
        return out
    }

    fun predict(data: FloatArray): FloatArray {
        val shape = if (nchw) {
            longArrayOf(1, inputChannels.toLong(), inputHeight.toLong(), inputWidth.toLong())
        } else {
            longArrayOf(1, inputHeight.toLong(), inputWidth.toLong(), inputChannels.toLong())
        }
        val tensor = OnnxTensor.createTensor(env, FloatBuffer.wrap(data), shape)
        try {
            val result = session.run(Collections.singletonMap(inputName, tensor))
            try {
                val out = result.get(0) as OnnxTensor
                val fb = out.floatBuffer
                val values = FloatArray(outputLength)
                fb.get(values, 0, minOf(values.size, fb.remaining()))
                return values
            } finally {
                result.close()
            }
        } finally {
            tensor.close()
        }
    }

    override fun close() {
        runCatching { session.close() }
    }

    companion object {
        const val ASSET_PATH = "babble/model.onnx"
        private val DEFAULT_SHAPE = longArrayOf(1, 1, 224, 224)
    }
}

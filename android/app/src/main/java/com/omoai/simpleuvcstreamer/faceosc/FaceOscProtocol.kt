package com.omoai.simpleuvcstreamer.faceosc

/**
 * VRChat native OSC face tracking input (created by VRChat / VRCFaceTracking
 * "Unified Expressions" keys):
 *
 *   address : /tracking/face/v1
 *   args    : one OSC blob (type tag `b`) with exactly 102 bytes, one byte per
 *             tracking key (value = byte / 255.0), in VRChat's documented order.
 *
 * Only the mouth/face keys are filled by the Babble model; eye/brow/neck keys
 * stay 0 (unsupported by this model).
 *
 * Reference:
 *   https://github.com/vrchat-community/creator-docs/blob/main/Docs/docs/avatars/face-tracking/osc.md
 *   Mapping derived from the VRCFaceTracking Babble module
 *   (Amoenus/VRCFT-Babble, BabbleExpressions.cs).
 */
object FaceOscProtocol {

    const val TRACKING_ADDRESS = "/tracking/face/v1"
    const val KEY_COUNT = 102

    /** Number of Babble model outputs (mouth/cheek/tongue blendshapes). */
    const val BABBLE_PARAM_COUNT = 45

    /** Babble output names, index order matches the model output (see BABBLE_TO_TRACKING). */
    val BABBLE_PARAM_NAMES: Array<String> = arrayOf(
        "cheekPuffLeft",      // 0
        "cheekPuffRight",     // 1
        "cheekSuckLeft",      // 2
        "cheekSuckRight",     // 3
        "jawOpen",            // 4
        "jawForward",         // 5
        "jawLeft",            // 6
        "jawRight",           // 7
        "noseSneerLeft",      // 8
        "noseSneerRight",     // 9
        "mouthFunnel",        // 10
        "mouthPucker",        // 11
        "mouthLeft",          // 12
        "mouthRight",         // 13
        "mouthRollUpper",     // 14
        "mouthRollLower",     // 15
        "mouthShrugUpper",    // 16
        "mouthShrugLower",    // 17
        "mouthClose",         // 18
        "mouthSmileLeft",     // 19
        "mouthSmileRight",    // 20
        "mouthFrownLeft",     // 21
        "mouthFrownRight",    // 22
        "mouthDimpleLeft",    // 23
        "mouthDimpleRight",   // 24
        "mouthUpperUpLeft",   // 25
        "mouthUpperUpRight",  // 26
        "mouthLowerDownLeft", // 27
        "mouthLowerDownRight",// 28
        "mouthPressLeft",     // 29
        "mouthPressRight",    // 30
        "mouthStretchLeft",   // 31
        "mouthStretchRight",  // 32
        "tongueOut",          // 33
        "tongueUp",           // 34
        "tongueDown",         // 35
        "tongueLeft",         // 36
        "tongueRight",        // 37
        "tongueRoll",         // 38
        "tongueBendDown",     // 39
        "tongueCurlUp",       // 40
        "tongueSquish",       // 41
        "tongueFlat",         // 42
        "tongueTwistLeft",    // 43
        "tongueTwistRight",   // 44
    )

    /**
     * Babble model output (45 values, index order matches Babble's own OSC
     * output order) -> Unified Expressions tracking-key indices in the
     * 102-byte VRChat blob.
     *
     *   0 cheekPuffLeft   -> CheekPuffLeft (33)
     *   1 cheekPuffRight  -> CheekPuffRight (32)
     *   2 cheekSuckLeft   -> CheekSuckLeft (35)
     *   3 cheekSuckRight  -> CheekSuckRight (34)
     *   4 jawOpen         -> JawOpen (36)
     *   5 jawForward      -> JawForward (39)
     *   6 jawLeft         -> JawLeft (38)
     *   7 jawRight        -> JawRight (37)
     *   8 noseSneerLeft   -> NoseSneerLeft (63)
     *   9 noseSneerRight  -> NoseSneerRight (62)
     *  10 mouthFunnel     -> LipFunnelUpper/Lower Left/Right (50..53)
     *  11 mouthPucker     -> LipPuckerUpper/Lower Left/Right (54..57)
     *  12 mouthLeft       -> MouthUpperLeft/MouthLowerLeft (67/69)
     *  13 mouthRight      -> MouthUpperRight/MouthLowerRight (66/68)
     *  14 mouthRollUpper  -> LipSuckUpperLeft/LipSuckUpperRight (45/44)
     *  15 mouthRollLower  -> LipSuckLowerLeft/LipSuckLowerRight (47/46)
     *  16 mouthShrugUpper -> MouthRaiserUpper (80)
     *  17 mouthShrugLower -> MouthRaiserLower (81)
     *  18 mouthClose      -> MouthClosed (43)
     *  19 mouthSmileLeft  -> MouthCornerPullLeft (71)
     *  20 mouthSmileRight -> MouthCornerPullRight (70)
     *  21 mouthFrownLeft  -> MouthFrownLeft (75)
     *  22 mouthFrownRight -> MouthFrownRight (74)
     *  23 mouthDimpleLeft -> MouthDimpleLeft (79)
     *  24 mouthDimpleRight-> MouthDimpleRight (78)
     *  25 mouthUpperUpLeft  -> MouthUpperUpLeft (59)
     *  26 mouthUpperUpRight -> MouthUpperUpRight (58)
     *  27 mouthLowerDownLeft  -> MouthLowerDownLeft (65)
     *  28 mouthLowerDownRight -> MouthLowerDownRight (64)
     *  29 mouthPressLeft  -> MouthPressLeft (83)
     *  30 mouthPressRight -> MouthPressRight (82)
     *  31 mouthStretchLeft  -> MouthStretchLeft (77)
     *  32 mouthStretchRight -> MouthStretchRight (76)
     *  33 tongueOut      -> TongueOut (86)
     *  34 tongueUp       -> TongueUp (87)
     *  35 tongueDown     -> TongueDown (88)
     *  36 tongueLeft     -> TongueLeft (90)
     *  37 tongueRight    -> TongueRight (89)
     *  38 tongueRoll     -> TongueRoll (91)
     *  39 tongueBendDown -> TongueBendDown (92)
     *  40 tongueCurlUp   -> TongueCurlUp (93)
     *  41 tongueSquish   -> TongueSquish (94)
     *  42 tongueFlat     -> TongueFlat (95)
     *  43 tongueTwistLeft  -> TongueTwistLeft (97)
     *  44 tongueTwistRight -> TongueTwistRight (96)
     */
    private val BABBLE_TO_TRACKING: Array<IntArray> = arrayOf(
        intArrayOf(33),             // 0  cheekPuffLeft
        intArrayOf(32),             // 1  cheekPuffRight
        intArrayOf(35),             // 2  cheekSuckLeft
        intArrayOf(34),             // 3  cheekSuckRight
        intArrayOf(36),             // 4  jawOpen
        intArrayOf(39),             // 5  jawForward
        intArrayOf(38),             // 6  jawLeft
        intArrayOf(37),             // 7  jawRight
        intArrayOf(63),             // 8  noseSneerLeft
        intArrayOf(62),             // 9  noseSneerRight
        intArrayOf(50, 51, 52, 53), // 10 mouthFunnel
        intArrayOf(54, 55, 56, 57), // 11 mouthPucker
        intArrayOf(67, 69),         // 12 mouthLeft
        intArrayOf(66, 68),         // 13 mouthRight
        intArrayOf(45, 44),         // 14 mouthRollUpper
        intArrayOf(47, 46),         // 15 mouthRollLower
        intArrayOf(80),             // 16 mouthShrugUpper
        intArrayOf(81),             // 17 mouthShrugLower
        intArrayOf(43),             // 18 mouthClose
        intArrayOf(71),             // 19 mouthSmileLeft
        intArrayOf(70),             // 20 mouthSmileRight
        intArrayOf(75),             // 21 mouthFrownLeft
        intArrayOf(74),             // 22 mouthFrownRight
        intArrayOf(79),             // 23 mouthDimpleLeft
        intArrayOf(78),             // 24 mouthDimpleRight
        intArrayOf(59),             // 25 mouthUpperUpLeft
        intArrayOf(58),             // 26 mouthUpperUpRight
        intArrayOf(65),             // 27 mouthLowerDownLeft
        intArrayOf(64),             // 28 mouthLowerDownRight
        intArrayOf(83),             // 29 mouthPressLeft
        intArrayOf(82),             // 30 mouthPressRight
        intArrayOf(77),             // 31 mouthStretchLeft
        intArrayOf(76),             // 32 mouthStretchRight
        intArrayOf(86),             // 33 tongueOut
        intArrayOf(87),             // 34 tongueUp
        intArrayOf(88),             // 35 tongueDown
        intArrayOf(90),             // 36 tongueLeft
        intArrayOf(89),             // 37 tongueRight
        intArrayOf(91),             // 38 tongueRoll
        intArrayOf(92),             // 39 tongueBendDown
        intArrayOf(93),             // 40 tongueCurlUp
        intArrayOf(94),             // 41 tongueSquish
        intArrayOf(95),             // 42 tongueFlat
        intArrayOf(97),             // 43 tongueTwistLeft
        intArrayOf(96),             // 44 tongueTwistRight
    )

    /**
     * Convert the 45 Babble model outputs into the 102-byte VRChat blob.
     * Values are clipped to 0..1 and encoded as round(value * 255).
     */
    fun buildFaceBlob(values: FloatArray, out: ByteArray = ByteArray(KEY_COUNT)): ByteArray {
        java.util.Arrays.fill(out, 0)
        val n = minOf(values.size, BABBLE_TO_TRACKING.size)
        for (i in 0 until n) {
            val v = values[i]
            if (v.isNaN()) continue
            val b = (v.coerceIn(0f, 1f) * 255f + 0.5f).toInt().coerceIn(0, 255).toByte()
            for (key in BABBLE_TO_TRACKING[i]) {
                if (key in 0 until KEY_COUNT) out[key] = b
            }
        }
        return out
    }

    /**
     * OSC message: address, type tag `,b`, blob (big-endian int32 size + payload + 4-byte pad).
     */
    fun buildOscMessage(blob: ByteArray): ByteArray {
        val addr = TRACKING_ADDRESS.toByteArray(Charsets.US_ASCII)
        val typeTag = ",b".toByteArray(Charsets.US_ASCII)
        val addrSize = pad4(addr.size + 1)
        val typeSize = pad4(typeTag.size + 1)
        val blobSize = pad4(blob.size)
        val buf = ByteArray(addrSize + typeSize + 4 + blobSize)
        var p = 0
        System.arraycopy(addr, 0, buf, p, addr.size)
        p += addrSize
        System.arraycopy(typeTag, 0, buf, p, typeTag.size)
        p += typeSize
        val len = blob.size
        buf[p++] = (len ushr 24).toByte()
        buf[p++] = (len ushr 16).toByte()
        buf[p++] = (len ushr 8).toByte()
        buf[p++] = len.toByte()
        System.arraycopy(blob, 0, buf, p, len)
        return buf
    }

    private fun pad4(n: Int): Int = ((n + 3) / 4) * 4
}

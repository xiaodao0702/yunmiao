package com.omoai.simpleuvcstreamer

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.view.LayoutInflater
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.ArrayAdapter
import android.widget.AutoCompleteTextView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.tabs.TabLayout
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.omoai.simpleuvcstreamer.facetrack.FaceTrackProtocol
import com.omoai.simpleuvcstreamer.faceosc.FaceOscBridge
import com.omoai.simpleuvcstreamer.faceosc.FaceOscProtocol
import com.omoai.simpleuvcstreamer.preview.FramePreviewController
import com.omoai.simpleuvcstreamer.service.BatteryKeepAlive
import com.omoai.simpleuvcstreamer.service.CaptureKeepAlive
import com.omoai.simpleuvcstreamer.service.CaptureService
import com.omoai.simpleuvcstreamer.stream.HttpStreamController
import com.omoai.simpleuvcstreamer.stream.NetworkAddresses
import com.omoai.simpleuvcstreamer.ui.FaceParamView
import com.omoai.simpleuvcstreamer.ui.SafeArea
import com.omoai.simpleuvcstreamer.usb.UsbAutoLaunch
import com.omoai.simpleuvcstreamer.usb.UvcDeviceFinder
import com.omoai.simpleuvcstreamer.util.AppPermissions
import com.omoai.simpleuvcstreamer.util.FileLogger
import com.omoai.simpleuvcstreamer.util.PermissionRationale
import com.omoai.simpleuvcstreamer.uvc.AutoStartPrefs
import com.omoai.simpleuvcstreamer.uvc.StreamMode
import com.omoai.simpleuvcstreamer.uvc.UvcNative

/**
 * UI only. USB capture and HTTP live in [CaptureService] so leaving this
 * screen does not tear down an active stream.
 *
 * Three camera slots are shown: each has its own device / resolution / fps,
 * preview and start switch, plus its own HTTP port and reachable URLs.
 */
class MainActivity : AppCompatActivity(), CaptureService.Listener {

    /** All views belonging to one camera slot. */
    private inner class SlotUi(val index: Int) {
        lateinit var title: TextView
        lateinit var tvStatus: TextView
        lateinit var tvFps: TextView
        lateinit var dropdownDevice: AutoCompleteTextView
        lateinit var layoutResolution: TextInputLayout
        lateinit var dropdownResolution: AutoCompleteTextView
        lateinit var layoutFps: TextInputLayout
        lateinit var dropdownFps: AutoCompleteTextView
        lateinit var switchStream: MaterialSwitch
        lateinit var switchPreview: MaterialSwitch
        lateinit var previewContainer: MaterialCardView
        lateinit var imagePreview: ImageView
        lateinit var streamTitle: TextView
        lateinit var editHttpPort: TextInputEditText
        lateinit var btnApplyHttpPort: MaterialButton
        lateinit var tvHttpState: TextView
        lateinit var listAccessUrls: LinearLayout
        lateinit var tvHttpNoUrls: TextView
        lateinit var previewController: FramePreviewController

        var suppressDeviceCallback = false
        var suppressResolutionCallback = false
        var suppressFpsCallback = false
        var lastAccessSignature: String = ""
        var lastHttpStateText: String = ""
        var lastDeviceSig: String = ""
        var lastModeSig: String = ""

        /**
         * deviceName of the camera currently shown in this slot's dropdown.
         * Resolving the camera by deviceName (not by the displayed label) keeps
         * two identical cameras selectable — labels/names are not unique.
         */
        var selectedDeviceName: String? = null
    }

    private val slotUis: Array<SlotUi> = Array(UvcNative.CAMERA_COUNT) { SlotUi(it) }

    /** Layout ids of the per-slot camera card / stream block includes. */
    private val slotCardIds = intArrayOf(R.id.cardCamera1, R.id.cardCamera2, R.id.cardCamera3)
    private val slotStreamIds = intArrayOf(R.id.streamBlock1, R.id.streamBlock2, R.id.streamBlock3)

    private lateinit var switchAutoStart: MaterialSwitch
    private lateinit var switchAutoLaunch: MaterialSwitch
    private lateinit var switchBattery: MaterialSwitch

    // 面捕眼追软件直连（眼追/面捕 DIY 摄像头协议）
    private lateinit var switchFaceTrack: MaterialSwitch
    private lateinit var tvFaceTrackStatus: TextView
    private lateinit var dropdownFaceTrackFlag1: AutoCompleteTextView
    private lateinit var dropdownFaceTrackFlag2: AutoCompleteTextView
    private lateinit var dropdownFaceTrackFlag3: AutoCompleteTextView
    private var suppressFaceTrackFlagCallback = false

    /** Last flag pushed into each position dropdown; avoids re-setting it every tick. */
    private val faceTrackFlagShown =
        IntArray(UvcNative.CAMERA_COUNT) { Int.MIN_VALUE }

    // 本机面捕 → VRChat（Babble ONNX 模型 + VRChat 原生 OSC 面捕）
    private lateinit var switchFaceOsc: MaterialSwitch
    private lateinit var tvFaceOscStatus: TextView
    private lateinit var dropdownFaceOscSource: AutoCompleteTextView
    private lateinit var editFaceOscHost: TextInputEditText
    private lateinit var editFaceOscPort: TextInputEditText
    private lateinit var btnApplyFaceOsc: MaterialButton
    private var suppressFaceOscSourceCallback = false
    private var faceOscSourceShown = Int.MIN_VALUE

    // 顶部标签页：摄像头连接 / 电脑连接 / 面捕与眼追
    private lateinit var tabBar: TabLayout
    private lateinit var pageCameras: View
    private lateinit var pageComputer: View
    private lateinit var pageTracking: View
    private lateinit var contentScroll: View

    // 面捕参数实时显示 + 面捕调试面板
    private lateinit var faceParamsView: FaceParamView
    private lateinit var tvFaceParamsEmpty: TextView
    private lateinit var tvFaceDebug: TextView
    private lateinit var btnCopyFaceDebug: MaterialButton
    private var lastFaceDebugText: String = ""
    private var paramsCleared = true

    private var capture: CaptureService? = null
    private var bound = false
    private var pendingAttachDevice: UsbDevice? = null
    private var uiResumed = false
    private var permissionDialogShowing = false
    private var keepAlivePromptedThisSession = false
    private var batterySkippedThisSession = false
    private var pendingBatteryAfterPerms = false
    private var pendingAfterKeepAlive: (() -> Unit)? = null

    /**
     * Quest / Horizon OS kills the process when the UsbAttachAlias that cold-started us
     * is disabled (DONT_KILL_APP is ignored). Never disable that alias for this instance.
     */
    private var launchedViaUsbAttach = false

    private val runtimePermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
            FileLogger.log("Runtime permissions: $result")
            val denied = result.filterValues { !it }.keys
            if (denied.isNotEmpty()) {
                FileLogger.log("Permissions denied: $denied (MJPEG video can still work)")
            }
            continueKeepAliveAfterPermissions()
        }

    private val batteryExemptionLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
            FileLogger.log("Battery exemption back, exempt=${BatteryKeepAlive.isExempt(this)}")
            syncBatterySwitch()
            finishKeepAliveChain()
        }

    private val fpsHandler = Handler(Looper.getMainLooper())
    private val fpsRunnable = object : Runnable {
        override fun run() {
            val session = capture
            if (session != null && UvcNative.isLibLoaded) {
                slotUis.forEach { ui ->
                    val snapshot = session.snapshot(ui.index)
                    if (snapshot.streaming) {
                        updateFpsText(ui, session.frameCountPerSecond(ui.index))
                    } else {
                        ui.tvFps.visibility = View.GONE
                    }
                }
            } else {
                slotUis.forEach { ui -> ui.tvFps.visibility = View.GONE }
            }
            refreshHttpUi(forceList = false)
            renderFaceTrack()
            renderFaceOsc()
            fpsHandler.postDelayed(this, 1000)
        }
    }

    /** ~10 Hz refresh of the face-param bars and debug panel while the tracking tab is visible. */
    private val debugRunnable = object : Runnable {
        override fun run() {
            if (!::pageTracking.isInitialized || pageTracking.visibility != View.VISIBLE) return
            refreshFaceParamsAndDebug()
            fpsHandler.postDelayed(this, 100)
        }
    }

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            val service = (binder as CaptureService.LocalBinder).service()
            capture = service
            bound = true
            service.addListener(this@MainActivity)
            pendingAttachDevice?.let {
                pendingAttachDevice = null
                service.onUsbAttachIntent(it)
            }
            FileLogger.log("CaptureService connected")
            maybePromptKeepAlive()
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            capture?.removeListener(this@MainActivity)
            capture = null
            bound = false
            FileLogger.log("CaptureService disconnected")
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        SafeArea.apply(this, R.id.main)
        FileLogger.log("--- App Started ---")
        launchedViaUsbAttach =
            intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED
        if (launchedViaUsbAttach) {
            FileLogger.log("Cold start via USB_DEVICE_ATTACHED — will not disable UsbAttachAlias")
        }

        switchAutoStart = findViewById(R.id.switchAutoStart)
        switchAutoLaunch = findViewById(R.id.switchAutoLaunch)
        switchBattery = findViewById(R.id.switchBattery)

        slotUis.forEach { bindSlot(it) }

        if (!UvcNative.isLibLoaded) {
            slotUis.forEach { it.tvStatus.text = getString(R.string.status_lib_missing) }
            FileLogger.log("FATAL: Library not loaded")
        }

        switchAutoStart.isChecked = AutoStartPrefs.isEnabled(this)
        switchAutoStart.setOnCheckedChangeListener { _, checked ->
            AutoStartPrefs.setEnabled(this, checked)
            if (checked) {
                slotUis.forEach { capture?.ensureHttpRunning(it.index) }
                refreshHttpUi(forceList = true)
            }
        }

        if (!launchedViaUsbAttach) {
            UsbAutoLaunch.syncFromPrefs(this)
        }
        switchAutoLaunch.isChecked = UsbAutoLaunch.isEnabled(this)
        switchAutoLaunch.setOnCheckedChangeListener { _, checked ->
            // Quest: never disable the alias that launched this task; prefs still update.
            UsbAutoLaunch.setEnabled(
                this,
                checked,
                applyComponent = !launchedViaUsbAttach || checked,
            )
        }

        switchBattery.setOnCheckedChangeListener { _, checked ->
            BatteryKeepAlive.setWanted(this, checked)
            if (checked && !BatteryKeepAlive.isExempt(this)) {
                BatteryKeepAlive.openExemptionUi(this)
            }
            fpsHandler.post { syncBatterySwitch() }
        }

        bindFaceTrackUi()
        bindFaceOscUi()
        bindFaceParamsAndDebugUi()
        setupTabs(savedInstanceState)

        handleUsbAttachIntent(intent)
        fpsHandler.post(fpsRunnable)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (::tabBar.isInitialized) {
            outState.putInt(KEY_TAB_INDEX, tabBar.selectedTabPosition)
        }
    }

    override fun onStart() {
        super.onStart()
        if (!bound) bindCaptureService()
    }

    override fun onResume() {
        super.onResume()
        uiResumed = true
        syncBatterySwitch()
        slotUis.forEach { ui ->
            if (ui.switchPreview.isChecked) {
                ui.previewController.setEnabled(true)
                ui.previewController.syncNative()
            }
        }
    }

    override fun onPause() {
        uiResumed = false
        slotUis.forEach { it.previewController.setEnabled(false) }
        // Quest: do not apply a "disabled" pref onto the alias that launched this task.
        if (!launchedViaUsbAttach) {
            UsbAutoLaunch.syncFromPrefs(this)
        }
        super.onPause()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleUsbAttachIntent(intent)
    }

    override fun onCaptureStateChanged() {
        runOnUiThread {
            renderCaptureState()
            maybePromptKeepAlive()
        }
    }

    // ------------------------------------------------------------- view binding

    private fun bindSlot(ui: SlotUi) {
        val cardId = slotCardIds[ui.index]
        val card = findViewById<View>(cardId)
        ui.title = card.findViewById(R.id.tvCameraTitle)
        ui.tvStatus = card.findViewById(R.id.tvStatus)
        ui.tvFps = card.findViewById(R.id.tvFps)
        ui.dropdownDevice = card.findViewById(R.id.dropdownDevice)
        ui.layoutResolution = card.findViewById(R.id.layoutResolution)
        ui.dropdownResolution = card.findViewById(R.id.dropdownResolution)
        ui.layoutFps = card.findViewById(R.id.layoutFps)
        ui.dropdownFps = card.findViewById(R.id.dropdownFps)
        ui.switchStream = card.findViewById(R.id.switchStream)
        ui.switchPreview = card.findViewById(R.id.switchPreview)
        ui.previewContainer = card.findViewById(R.id.previewContainer)
        ui.imagePreview = card.findViewById(R.id.imagePreview)
        ui.title.text = getString(R.string.camera_title, ui.index + 1)

        val streamRootId = slotStreamIds[ui.index]
        val streamRoot = findViewById<View>(streamRootId)
        ui.streamTitle = streamRoot.findViewById(R.id.tvStreamTitle)
        ui.editHttpPort = streamRoot.findViewById(R.id.editHttpPort)
        ui.btnApplyHttpPort = streamRoot.findViewById(R.id.btnApplyHttpPort)
        ui.tvHttpState = streamRoot.findViewById(R.id.tvHttpState)
        ui.listAccessUrls = streamRoot.findViewById(R.id.listAccessUrls)
        ui.tvHttpNoUrls = streamRoot.findViewById(R.id.tvHttpNoUrls)
        ui.streamTitle.text = getString(R.string.stream_block_title, ui.index + 1)

        ui.previewController = FramePreviewController(ui.imagePreview, ui.index)
        setDropdownEnabled(ui.layoutResolution, ui.dropdownResolution, enabled = false)
        setDropdownEnabled(ui.layoutFps, ui.dropdownFps, enabled = false)

        ui.switchPreview.isChecked = false
        ui.previewContainer.visibility = View.GONE
        ui.switchPreview.setOnCheckedChangeListener { _, checked ->
            FileLogger.log("[${ui.index}] Preview switch: $checked")
            ui.previewController.setEnabled(checked)
            ui.previewContainer.visibility = if (checked) View.VISIBLE else View.GONE
        }
        ui.switchStream.setOnCheckedChangeListener { _, isChecked ->
            onStreamSwitchChanged(ui.index, isChecked)
        }
        ui.btnApplyHttpPort.setOnClickListener { applyHttpPortFromUi(ui.index) }
        ui.editHttpPort.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                applyHttpPortFromUi(ui.index)
                true
            } else {
                false
            }
        }
        ui.dropdownDevice.setOnItemClickListener { _, _, pos, _ ->
            if (ui.suppressDeviceCallback) return@setOnItemClickListener
            val service = capture ?: return@setOnItemClickListener
            val device = service.uvcDevices.getOrNull(pos) ?: return@setOnItemClickListener
            ui.selectedDeviceName = device.deviceName
            service.selectDevice(ui.index, device)
        }
        ui.dropdownResolution.setOnItemClickListener { _, _, pos, _ ->
            if (ui.suppressResolutionCallback) return@setOnItemClickListener
            val mode = capture?.snapshot(ui.index)?.modes?.getOrNull(pos)
                ?: return@setOnItemClickListener
            capture?.setResolution(ui.index, mode)
        }
        ui.dropdownFps.setOnItemClickListener { _, _, _, _ ->
            if (ui.suppressFpsCallback) return@setOnItemClickListener
            val fps = StreamMode.parseFpsLabel(ui.dropdownFps.text?.toString().orEmpty())
                ?: return@setOnItemClickListener
            capture?.setFps(ui.index, fps)
        }
    }

    private fun bindCaptureService() {
        val intent = Intent(this, CaptureService::class.java)
        bindService(intent, connection, Context.BIND_AUTO_CREATE)
    }

    // ------------------------------------------------------- 面捕眼追软件直连 UI

    private fun bindFaceTrackUi() {
        switchFaceTrack = findViewById(R.id.switchFaceTrack)
        tvFaceTrackStatus = findViewById(R.id.tvFaceTrackStatus)
        dropdownFaceTrackFlag1 = findViewById(R.id.dropdownFaceTrackFlag1)
        dropdownFaceTrackFlag2 = findViewById(R.id.dropdownFaceTrackFlag2)
        dropdownFaceTrackFlag3 = findViewById(R.id.dropdownFaceTrackFlag3)

        bindFaceTrackPosition(0, dropdownFaceTrackFlag1)
        bindFaceTrackPosition(1, dropdownFaceTrackFlag2)
        bindFaceTrackPosition(2, dropdownFaceTrackFlag3)

        switchFaceTrack.setOnCheckedChangeListener { _, checked ->
            capture?.setFaceTrackEnabled(checked)
            renderFaceTrack()
        }
    }

    private fun bindFaceTrackPosition(index: Int, dropdown: AutoCompleteTextView) {
        dropdown.setAdapter(
            ArrayAdapter(this, R.layout.item_spinner_dropdown, FaceTrackProtocol.positionLabels)
        )
        // Position can be picked at any time; it only stamps the UDP frames while
        // 面捕眼追软件直连 is on, so the field stays interactive even when the switch
        // is off. Never re-configures the widget from the periodic render loop.
        dropdown.setOnClickListener {
            if (dropdown.isEnabled) dropdown.showDropDown()
        }
        dropdown.setOnItemClickListener { _, _, pos, _ ->
            if (suppressFaceTrackFlagCallback) return@setOnItemClickListener
            val flag = FaceTrackProtocol.positionValues.getOrElse(pos) { FaceTrackProtocol.FLAG_OFF }
            capture?.setFaceTrackFlag(index, flag)
            renderFaceTrack()
        }
    }

    private fun renderFaceTrack() {
        val service = capture ?: return
        if (!::switchFaceTrack.isInitialized) return
        val state = service.faceTrackState()
        if (switchFaceTrack.isChecked != state.enabled) {
            switchFaceTrack.setOnCheckedChangeListener(null)
            switchFaceTrack.isChecked = state.enabled
            switchFaceTrack.setOnCheckedChangeListener { _, checked ->
                capture?.setFaceTrackEnabled(checked)
                renderFaceTrack()
            }
        }
        tvFaceTrackStatus.text = when {
            !state.enabled -> getString(R.string.facetrack_status_off)
            state.connected -> getString(
                R.string.facetrack_status_connected,
                state.serverIp ?: "?",
                state.fps,
            )
            else -> getString(R.string.facetrack_status_waiting)
        }
        syncFaceTrackFlagText(0, dropdownFaceTrackFlag1, state.flags.getOrElse(0) { FaceTrackProtocol.FLAG_OFF })
        syncFaceTrackFlagText(1, dropdownFaceTrackFlag2, state.flags.getOrElse(1) { FaceTrackProtocol.FLAG_OFF })
        syncFaceTrackFlagText(2, dropdownFaceTrackFlag3, state.flags.getOrElse(2) { FaceTrackProtocol.FLAG_OFF })
    }

    /**
     * Only touch the dropdown when the flag really changed — a periodic
     * re-setText/setEnabled here would dismiss an open dropdown list.
     */
    private fun syncFaceTrackFlagText(index: Int, dropdown: AutoCompleteTextView, flag: Int) {
        if (faceTrackFlagShown[index] == flag) return
        faceTrackFlagShown[index] = flag
        suppressFaceTrackFlagCallback = true
        try {
            dropdown.setText(FaceTrackProtocol.labelFor(flag), false)
        } finally {
            suppressFaceTrackFlagCallback = false
        }
    }

    // ------------------------------------------------------- 面捕 → VRChat（OSC）UI

    private fun bindFaceOscUi() {
        switchFaceOsc = findViewById(R.id.switchFaceOsc)
        tvFaceOscStatus = findViewById(R.id.tvFaceOscStatus)
        dropdownFaceOscSource = findViewById(R.id.dropdownFaceOscSource)
        editFaceOscHost = findViewById(R.id.editFaceOscHost)
        editFaceOscPort = findViewById(R.id.editFaceOscPort)
        btnApplyFaceOsc = findViewById(R.id.btnApplyFaceOsc)

        val sourceLabels = Array(UvcNative.CAMERA_COUNT) { i ->
            getString(R.string.camera_title, i + 1)
        }
        dropdownFaceOscSource.setAdapter(
            ArrayAdapter(this, R.layout.item_spinner_dropdown, sourceLabels)
        )
        dropdownFaceOscSource.setOnClickListener {
            if (dropdownFaceOscSource.isEnabled) dropdownFaceOscSource.showDropDown()
        }
        dropdownFaceOscSource.setOnItemClickListener { _, _, pos, _ ->
            if (suppressFaceOscSourceCallback) return@setOnItemClickListener
            if (pos in 0 until UvcNative.CAMERA_COUNT) {
                capture?.setFaceOscSource(pos)
                renderFaceOsc()
            }
        }

        switchFaceOsc.setOnCheckedChangeListener { _, checked ->
            capture?.setFaceOscEnabled(checked)
            renderFaceOsc()
        }
        btnApplyFaceOsc.setOnClickListener { applyFaceOscFromUi() }
        editFaceOscHost.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                applyFaceOscFromUi()
                true
            } else {
                false
            }
        }
        editFaceOscPort.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                applyFaceOscFromUi()
                true
            } else {
                false
            }
        }
    }

    private fun applyFaceOscFromUi() {
        val service = capture ?: return
        val host = editFaceOscHost.text?.toString()?.trim().orEmpty()
        val port = editFaceOscPort.text?.toString()?.trim()?.toIntOrNull()
        if (host.isEmpty() || port == null || port !in 1..65535) {
            Toast.makeText(this, R.string.faceosc_bad_target, Toast.LENGTH_SHORT).show()
            return
        }
        service.setFaceOscTarget(host, port)
        renderFaceOsc()
    }

    private fun renderFaceOsc() {
        val service = capture ?: return
        if (!::switchFaceOsc.isInitialized) return
        val state: FaceOscBridge.State = service.faceOscState()
        if (switchFaceOsc.isChecked != state.enabled) {
            switchFaceOsc.setOnCheckedChangeListener(null)
            switchFaceOsc.isChecked = state.enabled
            switchFaceOsc.setOnCheckedChangeListener { _, checked ->
                capture?.setFaceOscEnabled(checked)
                renderFaceOsc()
            }
        }
        tvFaceOscStatus.text = when {
            !state.enabled -> getString(R.string.faceosc_status_off)
            state.error != null -> getString(R.string.faceosc_status_error, state.error)
            !state.modelReady -> getString(R.string.faceosc_status_loading)
            state.host.isBlank() -> getString(R.string.faceosc_status_no_target)
            state.sending -> getString(
                R.string.faceosc_status_sending,
                state.fps,
                state.host,
                state.port,
            )
            else -> getString(R.string.faceosc_status_waiting, state.sourceIndex + 1)
        }

        // Source camera dropdown: only touch it when the selection really changed.
        if (faceOscSourceShown != state.sourceIndex) {
            faceOscSourceShown = state.sourceIndex
            suppressFaceOscSourceCallback = true
            try {
                dropdownFaceOscSource.setText(
                    getString(R.string.camera_title, state.sourceIndex + 1),
                    false,
                )
            } finally {
                suppressFaceOscSourceCallback = false
            }
        }
        if (!editFaceOscHost.isFocused && editFaceOscHost.text.isNullOrEmpty() && state.host.isNotEmpty()) {
            editFaceOscHost.setText(state.host)
        }
        if (!editFaceOscPort.isFocused && editFaceOscPort.text.isNullOrEmpty()) {
            editFaceOscPort.setText(state.port.toString())
        }
    }

    // ----------------------------------------------------------- 顶部标签页

    private fun setupTabs(savedInstanceState: Bundle?) {
        tabBar = findViewById(R.id.tabBar)
        pageCameras = findViewById(R.id.pageCameras)
        pageComputer = findViewById(R.id.pageComputer)
        pageTracking = findViewById(R.id.pageTracking)
        contentScroll = findViewById(R.id.contentScroll)

        tabBar.addTab(tabBar.newTab().setText(R.string.tab_cameras))
        tabBar.addTab(tabBar.newTab().setText(R.string.tab_computer))
        tabBar.addTab(tabBar.newTab().setText(R.string.tab_tracking))
        tabBar.addOnTabSelectedListener(object : TabLayout.OnTabSelectedListener {
            override fun onTabSelected(tab: TabLayout.Tab) {
                showPage(tab.position)
            }

            override fun onTabUnselected(tab: TabLayout.Tab) = Unit

            override fun onTabReselected(tab: TabLayout.Tab) = Unit
        })

        val initial = savedInstanceState?.getInt(KEY_TAB_INDEX, 0) ?: 0
        if (initial in 0..2 && initial != 0) {
            tabBar.getTabAt(initial)?.select()
        }
        showPage(initial)
    }

    private fun showPage(index: Int) {
        if (!::pageCameras.isInitialized) return
        pageCameras.visibility = if (index == 0) View.VISIBLE else View.GONE
        pageComputer.visibility = if (index == 1) View.VISIBLE else View.GONE
        pageTracking.visibility = if (index == 2) View.VISIBLE else View.GONE
        if (::contentScroll.isInitialized) contentScroll.scrollTo(0, 0)
        fpsHandler.removeCallbacks(debugRunnable)
        if (index == 2) {
            refreshFaceParamsAndDebug()
            fpsHandler.post(debugRunnable)
        }
    }

    // ------------------------------------------------------- 面捕参数 / 调试面板

    private fun bindFaceParamsAndDebugUi() {
        faceParamsView = findViewById(R.id.faceParamsView)
        tvFaceParamsEmpty = findViewById(R.id.tvFaceParamsEmpty)
        tvFaceDebug = findViewById(R.id.tvFaceDebug)
        btnCopyFaceDebug = findViewById(R.id.btnCopyFaceDebug)
        btnCopyFaceDebug.setOnClickListener { copyFaceDebug() }
    }

    private fun refreshFaceParamsAndDebug() {
        val service = capture ?: return
        if (!::faceParamsView.isInitialized) return
        val state = service.faceOscState()
        val values = service.faceOscValues()
        if (values != null) {
            faceParamsView.setValues(values)
            paramsCleared = false
            if (tvFaceParamsEmpty.visibility != View.GONE) {
                tvFaceParamsEmpty.visibility = View.GONE
            }
        } else {
            if (!paramsCleared) {
                faceParamsView.clearValues()
                paramsCleared = true
            }
            if (tvFaceParamsEmpty.visibility != View.VISIBLE) {
                tvFaceParamsEmpty.visibility = View.VISIBLE
            }
        }
        val debug = buildFaceDebugText(state)
        if (debug != lastFaceDebugText) {
            lastFaceDebugText = debug
            tvFaceDebug.text = debug
        }
    }

    private fun buildFaceDebugText(s: FaceOscBridge.State): String {
        val sb = StringBuilder(512)
        sb.append("开关: ").append(if (s.enabled) "开" else "关").append('\n')
        sb.append("工作线程: ").append(if (s.threadAlive) "运行中" else "未运行").append('\n')
        if (s.modelReady) {
            sb.append("模型: 已加载 · 输入 ").append(s.inputWidth).append('×').append(s.inputHeight)
                .append(" → 输出 ").append(s.outputLength).append(" 路\n")
            sb.append("模型加载耗时: ").append(s.modelLoadMs).append(" ms\n")
        } else {
            sb.append("模型: 未加载\n")
        }
        sb.append("推理: 最近 ").append(s.lastInferMs).append(" ms · 平均 ").append(s.avgInferMs).append(" ms\n")
        sb.append("取帧: ").append(s.framesTaken)
            .append(" · OSC 已发: ").append(s.framesSent)
            .append(" · 解码失败: ").append(s.decodeFailures).append('\n')
        sb.append("最近 JPEG: ").append(s.lastFrameBytes).append(" 字节\n")
        val ago = if (s.lastSentAgoMs < 0) "无" else "${s.lastSentAgoMs} ms 前"
        sb.append("发送帧率: ").append(s.fps).append(" fps · 最近发送: ").append(ago).append('\n')
        sb.append("OSC: ").append(FaceOscProtocol.TRACKING_ADDRESS)
            .append(" · ").append(FaceOscProtocol.KEY_COUNT).append(" 字节 · 非零键 ")
            .append(s.nonZeroKeys).append('/').append(FaceOscProtocol.KEY_COUNT).append('\n')
        sb.append("目标: ").append(s.host.ifBlank { "（未填写）" }).append(':').append(s.port)
            .append(" · 源摄像头 ").append(s.sourceIndex + 1).append('\n')
        sb.append("错误: ").append(s.error ?: "无").append('\n')
        val logs = FileLogger.recentLines().filter { it.contains("FaceOsc") }.takeLast(8)
        if (logs.isNotEmpty()) {
            sb.append("--- 最近面捕日志 ---\n")
            logs.forEach { sb.append(it).append('\n') }
        }
        return sb.toString()
    }

    private fun copyFaceDebug() {
        val text = tvFaceDebug.text?.toString().orEmpty()
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("facedebug", text))
        Toast.makeText(this, R.string.facedebug_copied, Toast.LENGTH_SHORT).show()
    }

    // ---------------------------------------------------------------- keep-alive

    private fun maybePromptKeepAlive() {
        if (keepAlivePromptedThisSession) return
        val service = capture ?: return
        val waitingCamera = AppPermissions.missingCameraAccess(this) &&
            service.waitingCameraPermission
        val wantsKeepAlive = AutoStartPrefs.isEnabled(this) ||
            service.anyStreaming ||
            slotUis.any { CaptureKeepAlive.wantStreaming(this, it.index) } ||
            intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED ||
            waitingCamera
        if (!wantsKeepAlive) return
        if (AppPermissions.missing(this).isEmpty() &&
            (BatteryKeepAlive.isExempt(this) ||
                batterySkippedThisSession ||
                !BatteryKeepAlive.isWanted(this))
        ) {
            return
        }
        keepAlivePromptedThisSession = true
        ensureKeepAliveThen {
            capture?.onRuntimePermissionsReady()
        }
    }

    private fun ensureKeepAliveThen(after: () -> Unit) {
        val missing = AppPermissions.missing(this)
        val needBattery = BatteryKeepAlive.isWanted(this) &&
            !BatteryKeepAlive.isExempt(this) &&
            !batterySkippedThisSession
        if (missing.isEmpty() && !needBattery) {
            after()
            return
        }
        pendingAfterKeepAlive = after
        showKeepAliveRationale(missing, needBattery)
    }

    private fun showKeepAliveRationale(missing: Array<String>, needBattery: Boolean) {
        if (permissionDialogShowing) return
        permissionDialogShowing = true
        val goSettings = missing.isNotEmpty() && AppPermissions.anyPermanentlyDenied(this, missing)
        val title = if (goSettings) R.string.perm_dialog_denied_title else R.string.perm_dialog_title
        val message = if (goSettings) {
            getString(R.string.perm_dialog_denied_body)
        } else {
            PermissionRationale.message(this, missing.toList(), needBattery)
        }
        val positive = if (goSettings) R.string.perm_dialog_settings else R.string.perm_dialog_allow
        MaterialAlertDialogBuilder(this)
            .setTitle(title)
            .setMessage(message)
            .setPositiveButton(positive) { _, _ ->
                permissionDialogShowing = false
                if (goSettings) {
                    AppPermissions.openAppSettings(this)
                    if (needBattery) requestBatteryExemption() else finishKeepAliveChain()
                } else if (missing.isNotEmpty()) {
                    FileLogger.log("Requesting permissions after rationale: ${missing.toList()}")
                    AppPermissions.markAskedSystemPrompt(this, missing)
                    pendingBatteryAfterPerms = needBattery
                    runtimePermissionLauncher.launch(missing)
                } else {
                    requestBatteryExemption()
                }
            }
            .setNegativeButton(R.string.perm_dialog_later) { _, _ ->
                permissionDialogShowing = false
                if (needBattery) batterySkippedThisSession = true
                FileLogger.log("Keep-alive prompts skipped by user")
                finishKeepAliveChain()
            }
            .setOnCancelListener {
                permissionDialogShowing = false
                if (needBattery) batterySkippedThisSession = true
                finishKeepAliveChain()
            }
            .show()
    }

    private fun continueKeepAliveAfterPermissions() {
        val needBattery = pendingBatteryAfterPerms &&
            BatteryKeepAlive.isWanted(this) &&
            !BatteryKeepAlive.isExempt(this) &&
            !batterySkippedThisSession
        pendingBatteryAfterPerms = false
        if (needBattery) {
            requestBatteryExemption()
        } else {
            finishKeepAliveChain()
        }
    }

    private fun requestBatteryExemption() {
        try {
            batteryExemptionLauncher.launch(BatteryKeepAlive.requestExemptionIntent(this))
        } catch (t: Throwable) {
            FileLogger.log("Battery exemption launcher: ${t.message}")
            BatteryKeepAlive.openExemptionUi(this)
            finishKeepAliveChain()
        }
    }

    private fun finishKeepAliveChain() {
        val next = pendingAfterKeepAlive
        pendingAfterKeepAlive = null
        pendingBatteryAfterPerms = false
        next?.invoke()
    }

    private fun handleUsbAttachIntent(intent: Intent?) {
        if (intent?.action != UsbManager.ACTION_USB_DEVICE_ATTACHED) return
        val device = readUsbDeviceExtra(intent) ?: return
        FileLogger.log("USB attach intent: ${device.deviceName} ${device.productName}")
        val service = capture
        if (service == null) {
            pendingAttachDevice = device
            return
        }
        service.onUsbAttachIntent(device)
    }

    private fun readUsbDeviceExtra(intent: Intent): UsbDevice? {
        return if (Build.VERSION.SDK_INT >= 33) {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
        }
    }

    // ------------------------------------------------------------------ rendering

    private fun renderCaptureState() {
        slotUis.forEach { renderSlot(it) }
        renderFaceTrack()
        renderFaceOsc()
    }

    private fun renderSlot(ui: SlotUi) {
        val service = capture ?: return
        val snapshot = service.snapshot(ui.index)
        ui.tvStatus.text = snapshot.status
        syncStreamSwitch(ui, snapshot.streaming)
        bindDeviceDropdown(
            ui,
            service.uvcDevices,
            snapshot.device ?: service.uvcDevices.firstOrNull(),
        )
        bindModeDropdowns(ui, snapshot.modes, snapshot.selectedMode, snapshot.selectedFps)
        if (!ui.editHttpPort.isFocused) {
            val shown = ui.editHttpPort.text?.toString().orEmpty()
            if (shown != snapshot.httpPort.toString()) {
                ui.editHttpPort.setText(snapshot.httpPort.toString())
            }
        }
        renderHttpState(ui, snapshot, forceList = false)
        if (!snapshot.deviceOpen) {
            ui.previewController.clearFrame()
        } else if (snapshot.streaming && ui.switchPreview.isChecked && uiResumed) {
            ui.previewController.syncNative()
        }
    }

    private fun bindDeviceDropdown(ui: SlotUi, devices: List<UsbDevice>, selected: UsbDevice?) {
        val sig = devices.joinToString("|") { it.deviceName } + "#" + (selected?.deviceName ?: "")
        if (sig == ui.lastDeviceSig) return
        ui.lastDeviceSig = sig
        val labels = devices.map { UvcDeviceFinder.labelFor(it) }
        val selectedIndex = selected?.let { sel ->
            devices.indexOfFirst { it.deviceName == sel.deviceName }
        }?.takeIf { it >= 0 } ?: 0
        ui.selectedDeviceName = devices.getOrNull(selectedIndex)?.deviceName
        ui.suppressDeviceCallback = true
        ui.dropdownDevice.setAdapter(ArrayAdapter(this, R.layout.item_spinner_dropdown, labels))
        if (labels.isNotEmpty()) {
            ui.dropdownDevice.setText(labels[selectedIndex.coerceAtMost(labels.lastIndex)], false)
        } else {
            ui.dropdownDevice.setText("", false)
        }
        ui.suppressDeviceCallback = false
    }

    private fun bindModeDropdowns(
        ui: SlotUi,
        modes: List<StreamMode>,
        selected: StreamMode?,
        fps: Int,
    ) {
        val sig = modes.joinToString("|") { it.sizeLabel } + "#" + (selected?.sizeLabel ?: "") + "@$fps"
        if (sig == ui.lastModeSig) return
        ui.lastModeSig = sig
        val labels = modes.map { it.sizeLabel }
        ui.suppressResolutionCallback = true
        ui.dropdownResolution.setAdapter(ArrayAdapter(this, R.layout.item_spinner_dropdown, labels))
        if (selected != null && modes.isNotEmpty()) {
            ui.dropdownResolution.setText(selected.sizeLabel, false)
            setDropdownEnabled(ui.layoutResolution, ui.dropdownResolution, modes.size > 1)
            bindFpsDropdown(ui, selected, fps)
        } else {
            ui.dropdownResolution.setText("", false)
            setDropdownEnabled(ui.layoutResolution, ui.dropdownResolution, enabled = false)
            clearFpsDropdown(ui)
        }
        ui.suppressResolutionCallback = false
    }

    private fun bindFpsDropdown(ui: SlotUi, mode: StreamMode, preferFps: Int) {
        val labels = mode.fpsLabels()
        val selectedFps = mode.nearestFps(preferFps)
        ui.suppressFpsCallback = true
        ui.dropdownFps.setAdapter(ArrayAdapter(this, R.layout.item_spinner_dropdown, labels))
        ui.dropdownFps.setText("$selectedFps fps", false)
        setDropdownEnabled(ui.layoutFps, ui.dropdownFps, labels.size > 1)
        ui.suppressFpsCallback = false
    }

    private fun clearFpsDropdown(ui: SlotUi) {
        ui.suppressFpsCallback = true
        ui.dropdownFps.setAdapter(ArrayAdapter(this, R.layout.item_spinner_dropdown, emptyList<String>()))
        ui.dropdownFps.setText("", false)
        setDropdownEnabled(ui.layoutFps, ui.dropdownFps, enabled = false)
        ui.suppressFpsCallback = false
    }

    private fun setDropdownEnabled(
        layout: TextInputLayout,
        dropdown: AutoCompleteTextView,
        enabled: Boolean,
    ) {
        layout.isEnabled = enabled
        dropdown.isEnabled = enabled
        dropdown.isClickable = enabled
        layout.endIconMode = if (enabled) {
            TextInputLayout.END_ICON_DROPDOWN_MENU
        } else {
            TextInputLayout.END_ICON_NONE
        }
    }

    private fun applyHttpPortFromUi(index: Int) {
        val service = capture ?: return
        val ui = slotUis[index]
        val raw = ui.editHttpPort.text?.toString()?.trim().orEmpty()
        val p = raw.toIntOrNull()
        if (p == null || p !in 1..65535) {
            updateStatus(ui, getString(R.string.status_bad_port))
            ui.editHttpPort.setText(service.snapshot(index).httpPort.toString())
            refreshHttpUi()
            return
        }
        val ok = service.applyHttpPort(index, p)
        ui.editHttpPort.setText(service.snapshot(index).httpPort.toString())
        updateStatus(
            ui,
            if (ok) getString(R.string.status_http_ok, p) else getString(R.string.status_http_fail, p)
        )
        ui.lastAccessSignature = ""
        ui.lastHttpStateText = ""
        refreshHttpUi(forceList = true)
    }

    private fun refreshHttpUi(forceList: Boolean = false) {
        runOnUiThread {
            val service = capture ?: return@runOnUiThread
            slotUis.forEach { ui ->
                renderHttpState(ui, service.snapshot(ui.index), forceList)
            }
        }
    }

    private fun renderHttpState(
        ui: SlotUi,
        snapshot: CaptureService.SlotSnapshot,
        forceList: Boolean,
    ) {
        val state = if (snapshot.httpRunning) {
            getString(R.string.http_running, snapshot.httpPort, snapshot.httpClients)
        } else {
            getString(R.string.http_stopped, snapshot.httpPort)
        }
        if (state != ui.lastHttpStateText) {
            ui.lastHttpStateText = state
            ui.tvHttpState.text = state
        }
        if (forceList) {
            ui.lastAccessSignature = ""
        }
        renderAccessList(ui, snapshot.endpoints)
    }

    private fun renderAccessList(ui: SlotUi, endpoints: List<HttpStreamController.AccessEndpoint>) {
        val signature = endpoints.joinToString("|") { "${it.tier}:${it.url}" }
        if (signature == ui.lastAccessSignature && ui.listAccessUrls.childCount > 0) {
            ui.tvHttpNoUrls.visibility = if (endpoints.isEmpty()) View.VISIBLE else View.GONE
            return
        }
        ui.lastAccessSignature = signature
        ui.listAccessUrls.removeAllViews()

        if (endpoints.isEmpty()) {
            ui.tvHttpNoUrls.visibility = View.VISIBLE
            return
        }
        ui.tvHttpNoUrls.visibility = View.GONE

        val inflater = LayoutInflater.from(this)
        var lastTier: NetworkAddresses.AccessTier? = null
        for (ep in endpoints) {
            if (ep.tier != lastTier) {
                lastTier = ep.tier
                val header = inflater.inflate(R.layout.item_access_group, ui.listAccessUrls, false) as TextView
                header.text = when (ep.tier) {
                    NetworkAddresses.AccessTier.LAN -> getString(R.string.http_group_lan)
                    NetworkAddresses.AccessTier.OTHER -> getString(R.string.http_group_other)
                    NetworkAddresses.AccessTier.LOCAL -> getString(R.string.http_group_local)
                }
                header.setTextColor(
                    ContextCompat.getColor(
                        this,
                        when (ep.tier) {
                            NetworkAddresses.AccessTier.LAN -> R.color.signal
                            NetworkAddresses.AccessTier.OTHER -> R.color.text_secondary
                            NetworkAddresses.AccessTier.LOCAL -> R.color.text_muted
                        }
                    )
                )
                ui.listAccessUrls.addView(header)
            }

            val row = inflater.inflate(R.layout.item_access_url, ui.listAccessUrls, false)
            val badge = row.findViewById<TextView>(R.id.tvAccessBadge)
            val label = row.findViewById<TextView>(R.id.tvAccessLabel)
            val urlView = row.findViewById<TextView>(R.id.tvAccessUrl)
            val hint = row.findViewById<TextView>(R.id.tvAccessHint)

            label.text = "${ep.label} · ${ep.host}"
            urlView.text = ep.url

            when (ep.tier) {
                NetworkAddresses.AccessTier.LAN -> {
                    row.setBackgroundResource(R.drawable.bg_access_row_lan)
                    badge.visibility = View.VISIBLE
                    badge.text = getString(R.string.http_badge_recommend)
                    urlView.setTextColor(ContextCompat.getColor(this, R.color.signal))
                    hint.text = getString(R.string.http_hint_lan)
                    hint.setTextColor(ContextCompat.getColor(this, R.color.text_secondary))
                }
                NetworkAddresses.AccessTier.OTHER -> {
                    row.setBackgroundResource(R.drawable.bg_access_row_other)
                    badge.visibility = View.GONE
                    urlView.setTextColor(ContextCompat.getColor(this, R.color.text_secondary))
                    hint.text = getString(R.string.http_hint_other)
                    hint.setTextColor(ContextCompat.getColor(this, R.color.text_muted))
                }
                NetworkAddresses.AccessTier.LOCAL -> {
                    row.setBackgroundResource(R.drawable.bg_access_row_local)
                    badge.visibility = View.GONE
                    urlView.setTextColor(ContextCompat.getColor(this, R.color.text_muted))
                    hint.text = getString(R.string.http_hint_local)
                    hint.setTextColor(ContextCompat.getColor(this, R.color.text_muted))
                }
            }

            row.setOnClickListener { copyUrl(ep.url) }
            ui.listAccessUrls.addView(row)
        }
    }

    private fun copyUrl(url: String) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("stream", url))
        Toast.makeText(this, R.string.http_copied, Toast.LENGTH_SHORT).show()
    }

    // ------------------------------------------------------------------ actions

    private fun onStreamSwitchChanged(index: Int, isChecked: Boolean) {
        FileLogger.log("[$index] Switch changed: $isChecked")
        if (isChecked) {
            ensureKeepAliveThen { startCaptureFromUi(index) }
        } else {
            capture?.stopCapture(index, userInitiated = true)
        }
    }

    private fun startCaptureFromUi(index: Int) {
        val service = capture ?: return
        val ui = slotUis[index]
        // Resolve by deviceName first: two identical cameras share the same
        // product name, so label matching would always pick the first one.
        val byName = ui.selectedDeviceName?.let { name ->
            service.uvcDevices.firstOrNull { it.deviceName == name }
        }
        val device = byName ?: run {
            val label = ui.dropdownDevice.text?.toString()
            service.uvcDevices.firstOrNull { UvcDeviceFinder.labelFor(it) == label }
        }
        service.startCapture(index, device)
    }

    private fun syncStreamSwitch(ui: SlotUi, checked: Boolean) {
        if (ui.switchStream.isChecked == checked) return
        ui.switchStream.setOnCheckedChangeListener(null)
        ui.switchStream.isChecked = checked
        ui.switchStream.setOnCheckedChangeListener { _, isChecked ->
            onStreamSwitchChanged(ui.index, isChecked)
        }
    }

    private fun syncBatterySwitch() {
        val on = BatteryKeepAlive.isWanted(this) && BatteryKeepAlive.isExempt(this)
        if (switchBattery.isChecked == on) return
        switchBattery.setOnCheckedChangeListener(null)
        switchBattery.isChecked = on
        switchBattery.setOnCheckedChangeListener { _, checked ->
            BatteryKeepAlive.setWanted(this, checked)
            if (checked && !BatteryKeepAlive.isExempt(this)) {
                BatteryKeepAlive.openExemptionUi(this)
            }
            fpsHandler.post { syncBatterySwitch() }
        }
    }

    private fun updateStatus(ui: SlotUi, status: String) {
        runOnUiThread { ui.tvStatus.text = status }
    }

    private fun updateFpsText(ui: SlotUi, fps: Int) {
        runOnUiThread {
            ui.tvFps.visibility = View.VISIBLE
            ui.tvFps.text = getString(R.string.status_fps, fps)
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        fpsHandler.removeCallbacks(fpsRunnable)
        fpsHandler.removeCallbacks(debugRunnable)
        // Every slot was bound in onCreate, so the controllers are initialized here.
        slotUis.forEach { ui -> ui.previewController.release() }
        if (bound) {
            capture?.removeListener(this)
            runCatching { unbindService(connection) }
            bound = false
        }
        capture = null
    }

    companion object {
        private const val KEY_TAB_INDEX = "tab_index"
    }
}

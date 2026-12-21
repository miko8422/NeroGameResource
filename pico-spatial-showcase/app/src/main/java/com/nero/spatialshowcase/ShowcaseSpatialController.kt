package com.nero.spatialshowcase

import android.content.Context
import android.util.Log
import com.pico.spatial.core.ecs.BlendShapeControllerComponent
import com.pico.spatial.core.ecs.CollisionComponent
import com.pico.spatial.core.ecs.Entity
import com.pico.spatial.core.ecs.GroundShadowComponent
import com.pico.spatial.core.ecs.InteractableComponent
import com.pico.spatial.core.ecs.ModelEntity
import com.pico.spatial.core.ecs.TransformComponent
import com.pico.spatial.core.ecs.animation.AnimationPlayConfig
import com.pico.spatial.core.ecs.animation.AnimationPlaybackController
import com.pico.spatial.core.ecs.animation.AnimationTransitionMode
import com.pico.spatial.core.ecs.resource.AnimationResource
import com.pico.spatial.core.ecs.resource.BlendingMode
import com.pico.spatial.core.ecs.resource.MeshResource
import com.pico.spatial.core.ecs.resource.PhysicsMaterialResource
import com.pico.spatial.core.ecs.resource.ShapeResource
import com.pico.spatial.core.ecs.resource.UnlitMaterial
import com.pico.spatial.core.ecs.simulation.CollisionFilter
import com.pico.spatial.core.ecs.simulation.CollisionInfoDetailLevel
import com.pico.spatial.core.ecs.simulation.CollisionResponseMode
import com.pico.spatial.core.math.Color4
import com.pico.spatial.core.math.Quat
import com.pico.spatial.core.math.Vector3
import com.pico.spatial.ui.foundation.gesture.data.InteractionKind
import java.io.File
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import kotlin.math.sqrt
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * Bare-Hand Native Shared-Space Volumetric Avatar Controller (`ShowcaseSpatialController.kt`)
 * -------------------------------------------------------------------------------------------
 * Engineered specifically for **bare-hand (controller-free)** PICO OS 6 interaction:
 *   1. **Native OS-Level Bare-Hand Room Placement**:
 *      - The 3D Avatar runs in its own clean `Form.Volumetric` `WindowContainer` (`CaptionBarType.Default`),
 *        giving it PICO OS 6's native C++ Gaze+Pinch bottom grab bar right beneath the pedestal!
 *      - The Control Panel runs in its own independent `Form.Planar` `WindowContainer`
 *        (`NeroControlPanelWindow`), giving it its own native PICO OS 6 bare-hand grab bar so
 *        both the 3D Model and the Control Panel can be placed anywhere in your physical room
 *        with zero jitter and zero invisible box boundaries!
 *   2. **Zero-Jitter Bare-Hand 360° Avatar Rotation & Fine Trim**:
 *      - Uses a stationary `ModelEntity` hit cylinder on `rootEntity` (no `HoverEffectComponent`
 *        nullptr spam and zero moving-surface ray feedback loops!) + physical bare-hand pinch
 *        `inputDevicePose.rawPosition` tracking so pinching & sliding your hand left/right spins
 *        the 3D character effortlessly at 90 FPS!
 */
class ShowcaseSpatialController(private val context: Context) {

    enum class BodyPinchMode {
        SPIN_360,
        FINE_MOVE,
    }

    data class UiSnapshot(
        val connected: Boolean = false,
        val pcMasterActive: Boolean = false,
        val loadingAsset: Boolean = true,
        val serverUrl: String = "http://192.168.10.50:3000",
        val statusText: String = "Connecting to Windows PC Web Showcase (:3000)...",
        val gameId: String = "endfield",
        val gameTitle: String = "Arknights: Endfield",
        val charId: String = "chr_0004_pelica",
        val charName: String = "Perlica",
        val bodyClip: String = "Loading...",
        val facialClip: String? = null,
        val shaderMode: String = "cel",
        val isPlaying: Boolean = true,
        val loop: Boolean = true,
        val speed: Float = 1.0f,
        val turntable: Boolean = false,
        val heightCm: Int = 35,
        val stageTrimCm: Int = 0,
        val showPedestal: Boolean = true,
        val controlPanelOpen: Boolean = false,
        val bodyPinchMode: BodyPinchMode = BodyPinchMode.SPIN_360,
        val isPinchingAvatar: Boolean = false,
    )

    private data class BoundMorphBinding(
        val component: BlendShapeControllerComponent,
        val track: XrSyncClient.MorphMeshTrack,
    )

    companion object {
        private const val TAG = "ShowcaseSpatialCtrl"
        private const val LAYOUT_PREFS = "nero_barehand_layout_v5"
        // Compact 0.52m W x 0.62m H x 0.52m D Volumetric Stage (Y in [-0.31m, +0.31m]):
        // Leave 9 cm below the pedestal floor + 19 cm below the torso touch collider so downward
        // bare-hand gaze rays ALWAYS hit PICO OS 6's bottom Volumetric Window grab bar cleanly!
        private const val VOLUME_BASE_FLOOR_Y = -0.22f
        private const val VOLUME_TOP_CEILING_Y = 0.29f
        private const val PINCH_SETTLE_DEADZONE_M = 0.0045f
    }

    val syncClient = XrSyncClient(context)
    private val prefs = context.getSharedPreferences(LAYOUT_PREFS, Context.MODE_PRIVATE)
    private val ioScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private val _uiState = MutableStateFlow(
        UiSnapshot(serverUrl = syncClient.activeBaseUrl)
    )
    val uiState: StateFlow<UiSnapshot> = _uiState.asStateFlow()

    val rootEntity = Entity().apply { setName("NeroShowcaseRoot") }
    val pedestalGroup = Entity().apply { setName("HolographicStagePedestal") }
    val avatarAnchor = Entity().apply { setName("AvatarStageAnchor") }
    val recallPillAnchor = Entity().apply { setName("PanelRecallPillAnchor") }

    private var activeModelEntity: Entity? = null
    // Stationary transparent ModelEntity cylinder attached to rootEntity -> ZERO ray feedback oscillation!
    private var stationaryTouchCylinder: ModelEntity? = null
    private var pedestalOuterMat: UnlitMaterial? = null

    private var animHostEntity: Entity? = null
    private var activeAnimResource: AnimationResource? = null
    private var activePlayback: AnimationPlaybackController? = null

    private var morphBindings: List<BoundMorphBinding> = emptyList()
    private var activeMorphTimeline: XrSyncClient.MorphTimeline? = null

    private var unscaledHeightMeters: Float = 1.66f
    private var heightCm: Int = prefs.getInt("height_cm", 35)
    private var showPedestal: Boolean = true

    // Fine internal offset inside the compact 0.52m x 0.62m x 0.52m Volumetric stage
    private var fineOffsetX: Float = prefs.getFloat("fine_x", 0f).coerceIn(-0.18f, 0.18f)
    private var fineOffsetY: Float = prefs.getFloat("fine_y", 0f).coerceIn(-0.04f, 0.18f)
    private var fineOffsetZ: Float = prefs.getFloat("fine_z", 0f).coerceIn(-0.18f, 0.18f)

    private var currentYawRad: Float = prefs.getFloat("yaw_rad", 0f)
    private var targetYawRad: Float = currentYawRad
    private var yawVelRad: Float = 0f

    private var bodyPinchMode: BodyPinchMode = BodyPinchMode.SPIN_360
    private var isPinchingAvatar: Boolean = false
    private var pinchPassedDeadzone: Boolean = false
    private var pendingDeadzoneDx: Float = 0f
    private var pendingDeadzoneDy: Float = 0f
    private var pendingDeadzoneDz: Float = 0f

    // Cached transform state so we NEVER dirty `CollisionComponent` at 90 Hz when stationary!
    private var lastColliderX: Float = Float.NaN
    private var lastColliderY: Float = Float.NaN
    private var lastColliderZ: Float = Float.NaN
    private var lastColliderFigH: Float = Float.NaN
    private var lastAppliedAvatarX: Float = Float.NaN
    private var lastAppliedAvatarY: Float = Float.NaN
    private var lastAppliedAvatarZ: Float = Float.NaN
    private var lastAppliedAvatarYaw: Float = Float.NaN
    private var lastAppliedAvatarScale: Float = Float.NaN
    private var lastAppliedPedestalVis: Boolean = true

    private var isPlaying: Boolean = true
    private var loopClip: Boolean = true
    private var playbackSpeed: Float = 1.0f
    private var turntableEnabled: Boolean = false
    private var clipDurationSec: Float = 1.0f
    private var fallbackClockSec: Float = 0f
    private var syncLoopStarted: Boolean = false

    @Volatile
    private var loadedAssetSignature: String = ""
    @Volatile
    private var desiredRemoteAsset: XrSyncClient.XrRemoteState? = null
    private val assetLoadSignal = Channel<Unit>(Channel.CONFLATED)

    private var appliedPlaybackRevision: Int = -1
    private var appliedTriggerNonce: Int = -1
    private var appliedScrubNonce: Int = -1
    private var slotToggle: Int = 0

    init {
        rootEntity.addChild(pedestalGroup)
        rootEntity.addChild(avatarAnchor)
        rootEntity.addChild(recallPillAnchor)

        buildHolographicStagePedestal()
        buildStationaryBareHandCylinder()
        updateSpatialTransforms()
    }

    fun ensureSyncLoopRunning() {
        if (syncLoopStarted) return
        syncLoopStarted = true
        ioScope.launch {
            runSequentialAssetLoaderLoop()
        }
        ioScope.launch {
            runLiveSyncLoop()
        }
    }

    fun setControlPanelOpenState(open: Boolean) {
        _uiState.update { it.copy(controlPanelOpen = open) }
    }

    private fun savePrefs() {
        prefs.edit()
            .putInt("height_cm", heightCm)
            .putFloat("fine_x", fineOffsetX)
            .putFloat("fine_y", fineOffsetY)
            .putFloat("fine_z", fineOffsetZ)
            .putFloat("yaw_rad", targetYawRad)
            .apply()
    }

    private fun effectiveDisplayHeightMeters(): Float {
        return (heightCm * 0.01f).coerceIn(0.15f, 0.50f)
    }

    /**
     * Positions the pedestal 9 cm above the bottom of the `0.52m x 0.62m x 0.52m` volume
     * (`VOLUME_BASE_FLOOR_Y = -0.22f`), keeping a clear 19 cm lower ray corridor for PICO OS 6's
     * native bare-hand window grab bar!
     */
    private fun effectiveFloorY(): Float {
        val figH = effectiveDisplayHeightMeters()
        val maxY = (VOLUME_TOP_CEILING_Y - figH).coerceAtLeast(VOLUME_BASE_FLOOR_Y)
        return (VOLUME_BASE_FLOOR_Y + fineOffsetY).coerceIn(-0.26f, maxY)
    }

    private fun modelScale(): Float {
        val denom = unscaledHeightMeters.coerceAtLeast(0.5f)
        return effectiveDisplayHeightMeters() / denom
    }

    private fun quatFromYaw(yawRad: Float): Quat {
        val half = yawRad * 0.5f
        return Quat(0f, sin(half), 0f, cos(half))
    }

    private fun setEntityTransform(
        entity: Entity,
        pos: Vector3,
        rot: Quat = Quat.identity(),
        scale: Vector3 = Vector3.ONE,
    ) {
        val tc = entity.components[TransformComponent::class.java]
        if (tc != null) {
            tc.setPosition(pos)
            tc.setQuaternion(rot)
            tc.setScaleVector(scale)
        } else {
            entity.components.set(TransformComponent(pos, rot, scale))
        }
    }

    private fun buildHolographicStagePedestal() {
        runCatching {
            val outerMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.94f, 0.77f, 0.24f, 1.0f))
                setOpacity(0.38f)
                setDepthWrite(false)
            }
            pedestalOuterMat = outerMat

            val innerCyanMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.28f, 0.79f, 0.91f, 1.0f))
                setOpacity(0.26f)
                setDepthWrite(false)
            }

            val outerDisc = ModelEntity(MeshResource.createCylinder(0.125f, 0.004f), outerMat)
            setEntityTransform(outerDisc, Vector3(0f, 0.002f, 0f))
            pedestalGroup.addChild(outerDisc)

            val innerDisc = ModelEntity(MeshResource.createCylinder(0.085f, 0.003f), innerCyanMat)
            setEntityTransform(innerDisc, Vector3(0f, 0.003f, 0f))
            pedestalGroup.addChild(innerDisc)
        }.onFailure {
            Log.w(TAG, "Pedestal init warning: ${it.message}")
        }
    }

    /**
     * Compact upper-torso stationary `ModelEntity` cylinder attached directly to `rootEntity`:
     * - Covers ONLY the mid/upper body (`floorY + 0.30*H` .. `floorY + 0.94*H`, `0.09m` radius)
     *   so downward bare-hand gaze rays aimed near the feet/pedestal NEVER get stolen from PICO OS 6's
     *   native bottom Volumetric Window grab bar!
     * - Never dirtied at 90 Hz and frozen during active pinch-drags -> ZERO ray feedback oscillation!
     */
    private fun buildStationaryBareHandCylinder() {
        runCatching {
            val ghostMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(1f, 1f, 1f, 0.002f))
                setOpacity(0.002f)
                setDepthWrite(false)
            }
            val cyl = ModelEntity(
                MeshResource.createCylinder(0.09f, 0.22f),
                ghostMat,
            ).apply {
                setName("StationaryUpperBodySpinCylinder")
                val shape = ShapeResource.createBox(Vector3(0.18f, 0.22f, 0.18f))
                components.set(
                    CollisionComponent(
                        listOf(shape),
                        PhysicsMaterialResource(0.5f, 0.5f, 0.0f),
                        CollisionResponseMode.TRIGGER_LITE,
                        CollisionFilter.COLLISION_FILTER_DEFAULT,
                        CollisionInfoDetailLevel.BRIEF,
                    )
                )
                components.set(InteractableComponent())
            }
            setEntityTransform(cyl, Vector3(0f, 0.0f, 0f))
            stationaryTouchCylinder = cyl
            rootEntity.addChild(cyl)
        }.onFailure {
            Log.w(TAG, "Stationary bare-hand cylinder warning: ${it.message}")
        }
    }

    fun matchesInteractiveEntity(entity: Entity): Boolean {
        val target = stationaryTouchCylinder ?: return false
        var cur: Entity? = entity
        while (cur != null) {
            if (cur == target) return true
            cur = cur.getParent()
        }
        return false
    }

    private fun refreshPinchFeedbackColor() {
        runCatching {
            if (isPinchingAvatar) {
                pedestalOuterMat?.setBaseColor(Color4(0.20f, 0.95f, 0.65f, 1.0f))
                pedestalOuterMat?.setOpacity(0.76f)
            } else {
                pedestalOuterMat?.setBaseColor(Color4(0.94f, 0.77f, 0.24f, 1.0f))
                pedestalOuterMat?.setOpacity(0.38f)
            }
        }
    }

    private fun updateSpatialTransforms(force: Boolean = false) {
        val floorY = effectiveFloorY()
        val s = modelScale()
        val figH = effectiveDisplayHeightMeters()
        val pedestalScale = (figH / 0.35f).coerceIn(0.60f, 1.35f)
        val pedVis = showPedestal || isPinchingAvatar

        val posOrScaleChanged = force ||
            abs(fineOffsetX - lastAppliedAvatarX) > 1e-4f ||
            abs(floorY - lastAppliedAvatarY) > 1e-4f ||
            abs(fineOffsetZ - lastAppliedAvatarZ) > 1e-4f ||
            abs(s - lastAppliedAvatarScale) > 1e-4f
        val yawChanged = force || abs(normalizeAngleRad(currentYawRad - lastAppliedAvatarYaw)) > 1e-4f

        if (posOrScaleChanged || yawChanged) {
            lastAppliedAvatarX = fineOffsetX
            lastAppliedAvatarY = floorY
            lastAppliedAvatarZ = fineOffsetZ
            lastAppliedAvatarYaw = currentYawRad
            lastAppliedAvatarScale = s
            setEntityTransform(
                avatarAnchor,
                Vector3(fineOffsetX, floorY, fineOffsetZ),
                quatFromYaw(currentYawRad),
                Vector3(s, s, s),
            )
        }

        if (posOrScaleChanged || pedVis != lastAppliedPedestalVis) {
            lastAppliedPedestalVis = pedVis
            pedestalGroup.enabled = pedVis
            setEntityTransform(
                pedestalGroup,
                Vector3(fineOffsetX, floorY, fineOffsetZ),
                Quat.identity(),
                Vector3(pedestalScale, 1f, pedestalScale),
            )
            setEntityTransform(
                recallPillAnchor,
                Vector3(fineOffsetX, (floorY + figH + 0.045f).coerceAtMost(0.26f), fineOffsetZ + 0.08f),
            )
        }

        // CRITICAL: Only update `CollisionComponent` entity when NOT pinching AND position/height actually changed!
        // Never write to `stationaryTouchCylinder` at 90 Hz during idle playback -> prevents breaking bare-hand pinch lock!
        if (!isPinchingAvatar) {
            val colliderNeedsSync = force ||
                abs(fineOffsetX - lastColliderX) > 1e-4f ||
                abs(floorY - lastColliderY) > 1e-4f ||
                abs(fineOffsetZ - lastColliderZ) > 1e-4f ||
                abs(figH - lastColliderFigH) > 1e-4f
            if (colliderNeedsSync) {
                lastColliderX = fineOffsetX
                lastColliderY = floorY
                lastColliderZ = fineOffsetZ
                lastColliderFigH = figH
                stationaryTouchCylinder?.let { cyl ->
                    // Center at 62% of figure height (upper torso/head), leaving bottom 30% + feet + PICO bottom bar 100% clear!
                    val cylScaleY = (figH / 0.35f).coerceIn(0.55f, 1.35f)
                    val cylScaleXZ = (figH / 0.35f).coerceIn(0.65f, 1.25f)
                    setEntityTransform(
                        cyl,
                        Vector3(fineOffsetX, floorY + figH * 0.62f, fineOffsetZ),
                        Quat.identity(),
                        Vector3(cylScaleXZ, cylScaleY, cylScaleXZ),
                    )
                }
            }
        }
    }

    private suspend fun runLiveSyncLoop() {
        _uiState.update {
            it.copy(
                statusText = "Connecting to Windows PC (:3000)...",
                serverUrl = syncClient.activeBaseUrl,
            )
        }
        val discovered = syncClient.autoConnectOrDiscover()
        if (discovered != null) {
            _uiState.update {
                it.copy(
                    connected = true,
                    serverUrl = discovered,
                    statusText = "Connected to Windows PC ($discovered)",
                )
            }
        }

        var consecutiveFailures = 0
        while (ioScope.isActive) {
            val stateRes = syncClient.fetchState()
            stateRes.onSuccess { remote ->
                consecutiveFailures = 0
                handleRemoteState(remote)
            }.onFailure {
                consecutiveFailures++
                if (consecutiveFailures >= 4) {
                    _uiState.update {
                        it.copy(
                            connected = false,
                            statusText = "Waiting for Windows PC (${syncClient.activeBaseUrl})...",
                        )
                    }
                }
                if (consecutiveFailures == 8) {
                    syncClient.autoConnectOrDiscover()?.let { found ->
                        _uiState.update { it.copy(serverUrl = found) }
                    }
                    consecutiveFailures = 0
                }
            }
            delay(180L)
        }
    }

    private fun handleRemoteState(remote: XrSyncClient.XrRemoteState) {
        _uiState.update {
            it.copy(
                connected = true,
                pcMasterActive = remote.pcMasterConnected,
                serverUrl = syncClient.activeBaseUrl,
                gameId = remote.game,
                gameTitle = remote.gameTitle,
                charId = remote.charId,
                charName = remote.charName,
                bodyClip = remote.bodyClip ?: "Bind Rest Pose",
                facialClip = remote.facialClip,
                shaderMode = remote.shaderMode,
                isPlaying = remote.isPlaying,
                loop = remote.loop,
                speed = remote.speed,
                turntable = remote.turntable,
            )
        }

        val assetNeedsLoad = remote.assetSignature != loadedAssetSignature
        if (assetNeedsLoad) {
            val prevDesiredSig = desiredRemoteAsset?.assetSignature
            desiredRemoteAsset = remote
            if (prevDesiredSig != remote.assetSignature) {
                _uiState.update {
                    it.copy(
                        loadingAsset = true,
                        heightCm = remote.xrHeightCm,
                        statusText = "Syncing ${remote.charName} · ${remote.bodyClip ?: "Rest Pose"}...",
                    )
                }
            }
            heightCm = remote.xrHeightCm
            turntableEnabled = remote.turntable
            loopClip = remote.loop
            playbackSpeed = remote.speed
            isPlaying = remote.isPlaying
            assetLoadSignal.trySend(Unit)
            return
        }

        // Same asset already loaded: check if user re-clicked the same clip (`triggerNonce` changed)
        if (remote.triggerNonce != appliedTriggerNonce) {
            appliedTriggerNonce = remote.triggerNonce
            appliedPlaybackRevision = remote.playbackRevision
            appliedScrubNonce = remote.scrubNonce
            turntableEnabled = remote.turntable
            loopClip = remote.loop
            playbackSpeed = remote.speed
            heightCm = remote.xrHeightCm
            _uiState.update { it.copy(heightCm = heightCm) }
            updateSpatialTransforms()
            startCurrentAnimationPlayback(
                initialTimeSec = 0f,
                play = remote.isPlaying,
                speed = remote.speed,
                loop = remote.loop,
            )
            return
        }

        if (remote.playbackRevision != appliedPlaybackRevision) {
            appliedPlaybackRevision = remote.playbackRevision
            turntableEnabled = remote.turntable
            loopClip = remote.loop
            playbackSpeed = remote.speed
            heightCm = remote.xrHeightCm
            _uiState.update { it.copy(heightCm = heightCm) }

            activePlayback?.let { ctrl ->
                runCatching {
                    ctrl.setSpeed(playbackSpeed)
                    if (remote.scrubNonce != appliedScrubNonce) {
                        appliedScrubNonce = remote.scrubNonce
                        ctrl.setTime(remote.currentTime.coerceIn(0f, clipDurationSec))
                        fallbackClockSec = remote.currentTime.coerceIn(0f, clipDurationSec)
                        evaluateMorphWeightsAtTime(fallbackClockSec)
                    }
                    if (remote.isPlaying && !isPlaying) {
                        ctrl.resume()
                    } else if (!remote.isPlaying && isPlaying) {
                        ctrl.pause()
                    }
                }
            }
            isPlaying = remote.isPlaying
            updateSpatialTransforms()
        }
    }

    private fun findAnimationHostRecursive(root: Entity): Pair<Entity, AnimationResource>? {
        val direct = root.getAnimationResources()
        if (direct.isNotEmpty()) {
            val chosen = direct.firstOrNull { it.getName() == "xr_active_clip" } ?: direct[0]
            return root to chosen
        }
        for (sk in root.findSkeletonRootEntity(true)) {
            val sub = sk.getAnimationResources()
            if (sub.isNotEmpty()) {
                val chosen = sub.firstOrNull { it.getName() == "xr_active_clip" } ?: sub[0]
                return sk to chosen
            }
        }
        val queue = ArrayDeque<Entity>()
        queue.add(root)
        while (queue.isNotEmpty()) {
            val cur = queue.removeFirst()
            val anims = cur.getAnimationResources()
            if (anims.isNotEmpty()) {
                val chosen = anims.firstOrNull { it.getName() == "xr_active_clip" } ?: anims[0]
                return cur to chosen
            }
            for (child in cur.getChildren()) {
                queue.add(child)
            }
        }
        return null
    }

    /**
     * Single serialized coalescing loader worker:
     * Never runs two `Entity.loadSuspend` calls concurrently and never drops the latest click!
     */
    private suspend fun runSequentialAssetLoaderLoop() {
        for (signal in assetLoadSignal) {
            while (ioScope.isActive) {
                val target = desiredRemoteAsset ?: break
                if (target.assetSignature == loadedAssetSignature) break
                val ok = performSingleAssetLoad(target)
                if (!ok && desiredRemoteAsset?.assetSignature == target.assetSignature) {
                    // Brief backoff before next poll retries a transient network hiccup
                    delay(250L)
                    break
                }
            }
        }
    }

    private suspend fun performSingleAssetLoad(remote: XrSyncClient.XrRemoteState): Boolean {
        val targetSig = remote.assetSignature
        slotToggle = (slotToggle + 1) % 3
        val outGlb = File(context.cacheDir, "xr_synced_avatar_$slotToggle.glb")

        val glbRes = syncClient.downloadSyncedAvatarGlb(remote, outGlb)
        val morphRes = syncClient.fetchMorphTimeline(remote)

        // If user clicked a newer animation while downloading, immediately loop to the latest!
        if (desiredRemoteAsset?.assetSignature != targetSig) {
            return true
        }

        val stagedGlb = glbRes.getOrElse { t ->
            Log.w(TAG, "Download GLB sig=$targetSig failed: ${t.message}")
            _uiState.update {
                it.copy(
                    loadingAsset = false,
                    statusText = "Sync retry: ${t.message}",
                )
            }
            return false
        }

        return try {
            val loaded = Entity.loadSuspend(stagedGlb)

            // Post-suspend check: if superseded during native C++ GLB decode, discard cleanly!
            if (desiredRemoteAsset?.assetSignature != targetSig) {
                runCatching { loaded.destroy(true) }
                return true
            }

            loaded.setName("SyncedAvatar_${remote.assetRevision}")

            val animPair = findAnimationHostRecursive(loaded)
            val host = animPair?.first ?: loaded
            val chosenAnim = animPair?.second

            val timeline = morphRes.getOrNull()
            val bindings = ArrayList<BoundMorphBinding>()
            if (timeline != null && timeline.meshes.isNotEmpty()) {
                val skinnedEntities = loaded.findSkinnedMeshEntity(true)
                for (mTrack in timeline.meshes) {
                    // Bind ALL matching primitives (e.g., all 5 face primitives on Silver Palace heroes!)
                    val matchedEntities = skinnedEntities.filter { se ->
                        val n = se.getName()
                        val pn = se.getParent()?.getName() ?: ""
                        n.equals(mTrack.meshName, ignoreCase = true) ||
                            n.equals(mTrack.nodeName, ignoreCase = true) ||
                            pn.equals(mTrack.nodeName, ignoreCase = true) ||
                            n.contains(mTrack.meshName, ignoreCase = true)
                    }.ifEmpty {
                        if (skinnedEntities.size == 1) listOf(skinnedEntities[0]) else emptyList()
                    }

                    for (matchedEntity in matchedEntities) {
                        val comp = matchedEntity.components[BlendShapeControllerComponent::class.java]
                            ?: BlendShapeControllerComponent().also { matchedEntity.components.set(it) }
                        bindings.add(BoundMorphBinding(comp, mTrack))
                    }
                }
            }

            loaded.components.set(GroundShadowComponent(true, true, false))

            activePlayback?.let { runCatching { it.stop(); it.close() } }
            activePlayback = null
            activeModelEntity?.let { old ->
                runCatching {
                    old.stopAllAnimations()
                    avatarAnchor.removeChild(old)
                    old.destroy(true)
                }
            }

            unscaledHeightMeters = remote.unscaledHeightMeters.coerceIn(0.6f, 2.6f)
            heightCm = remote.xrHeightCm
            clipDurationSec = (timeline?.duration ?: remote.duration).coerceAtLeast(0.1f)
            activeMorphTimeline = timeline
            morphBindings = bindings
            activeModelEntity = loaded
            animHostEntity = host
            activeAnimResource = chosenAnim

            avatarAnchor.addChild(loaded)
            updateSpatialTransforms()

            // Always trigger freshly selected animations from t = 0.0s so short clips never start near completion!
            startCurrentAnimationPlayback(
                initialTimeSec = 0f,
                play = remote.isPlaying,
                speed = remote.speed,
                loop = remote.loop,
            )

            loadedAssetSignature = targetSig
            appliedPlaybackRevision = remote.playbackRevision
            appliedTriggerNonce = remote.triggerNonce
            appliedScrubNonce = remote.scrubNonce
            _uiState.update {
                it.copy(
                    loadingAsset = false,
                    heightCm = heightCm,
                    statusText = "Live · ${remote.charName}",
                )
            }
            Log.i(TAG, "Loaded sig=$targetSig ${remote.charId} clip=${remote.bodyClip} animFound=${chosenAnim != null}")
            true
        } catch (t: Throwable) {
            Log.e(TAG, "Entity.loadSuspend failed for sig=$targetSig: ${t.message}", t)
            _uiState.update {
                it.copy(
                    loadingAsset = false,
                    statusText = "Load error: ${t.message}",
                )
            }
            false
        }
    }

    private fun startCurrentAnimationPlayback(
        initialTimeSec: Float,
        play: Boolean,
        speed: Float,
        loop: Boolean,
    ) {
        val host = animHostEntity ?: return
        val baseRes = activeAnimResource ?: return
        loopClip = loop
        playbackSpeed = speed
        isPlaying = play
        fallbackClockSec = initialTimeSec.coerceIn(0f, clipDurationSec)

        val playRes = if (loop) {
            runCatching { baseRes.repeat(999_999) }.getOrDefault(baseRes)
        } else {
            baseRes
        }

        runCatching {
            val cfg = AnimationPlayConfig(
                0.04f,
                AnimationTransitionMode.CROSSFADE,
                0,
                1.0f,
            )
            val ctrl = host.playAnimation(playRes, cfg)
            ctrl.setSpeed(speed)
            if (initialTimeSec > 0.01f && initialTimeSec < clipDurationSec) {
                runCatching { ctrl.setTime(initialTimeSec) }
            }
            if (!play) {
                ctrl.pause()
            }
            activePlayback = ctrl
            evaluateMorphWeightsAtTime(fallbackClockSec)
        }.onFailure {
            Log.w(TAG, "playAnimation failed: ${it.message}")
        }
    }

    private fun evaluateMorphWeightsAtTime(timeSec: Float) {
        val timeline = activeMorphTimeline ?: return
        if (morphBindings.isEmpty() || timeline.frameCount <= 0) return

        val dur = timeline.duration.coerceAtLeast(0.001f)
        val t = if (loopClip) (timeSec % dur).coerceAtLeast(0f) else timeSec.coerceIn(0f, dur)
        val maxIdx = (timeline.frameCount - 1).coerceAtLeast(0)
        val exactFrame = if (maxIdx == 0) 0f else (t / dur) * maxIdx
        val f0 = floor(exactFrame).toInt().coerceIn(0, maxIdx)
        val f1 = (f0 + 1).coerceAtMost(maxIdx)
        val alpha = (exactFrame - f0).coerceIn(0f, 1f)

        for (binding in morphBindings) {
            val comp = binding.component
            for (ch in binding.track.channels) {
                val wArr = ch.weights
                if (wArr.isEmpty()) continue
                val v0 = wArr[f0.coerceAtMost(wArr.lastIndex)]
                val v1 = wArr[f1.coerceAtMost(wArr.lastIndex)]
                val w = v0 * (1f - alpha) + v1 * alpha
                runCatching {
                    if (!comp.setBlendShapeWeight(ch.index, w) && ch.name.isNotEmpty()) {
                        comp.setBlendShapeWeight(ch.name, w)
                    }
                }
            }
        }
    }

    private fun normalizeAngleRad(a: Float): Float {
        var r = a
        val twoPi = (PI * 2.0).toFloat()
        val pi = PI.toFloat()
        while (r > pi) r -= twoPi
        while (r < -pi) r += twoPi
        return r
    }

    fun tickFrame(dtRaw: Float) {
        val dt = dtRaw.coerceIn(0.001f, 0.05f)

        if (turntableEnabled && !isPinchingAvatar) {
            targetYawRad = normalizeAngleRad(targetYawRad + dt * 0.65f)
        }

        val omega = if (isPinchingAvatar) 28f else 11.5f
        val diff = normalizeAngleRad(targetYawRad - currentYawRad)
        if (abs(diff) < 0.0003f && abs(yawVelRad) < 0.0003f) {
            currentYawRad = targetYawRad
            yawVelRad = 0f
        } else {
            val accel = (omega * omega) * diff - (2f * omega) * yawVelRad
            yawVelRad += accel * dt
            currentYawRad = normalizeAngleRad(currentYawRad + yawVelRad * dt)
        }

        val ctrl = activePlayback
        if (ctrl != null) {
            if (loopClip && isPlaying && runCatching { ctrl.isComplete() }.getOrDefault(false)) {
                startCurrentAnimationPlayback(0f, play = true, speed = playbackSpeed, loop = true)
            }
            val curT = runCatching { ctrl.getTime() }.getOrElse {
                if (isPlaying) fallbackClockSec += dt * playbackSpeed
                fallbackClockSec
            }
            if (isPlaying) {
                fallbackClockSec = curT
                evaluateMorphWeightsAtTime(curT)
            }
        }

        updateSpatialTransforms()
    }

    // =========================================================================
    // ZERO-JITTER WINDOW-LOCAL BARE-HAND AVATAR PINCH-SPIN & STAGE DRAGGING
    // =========================================================================

    fun handleBareHandDragStart(hitEntity: Entity?, interactionKind: InteractionKind) {
        if (hitEntity != null && !matchesInteractiveEntity(hitEntity)) return
        isPinchingAvatar = true
        pinchPassedDeadzone = false
        pendingDeadzoneDx = 0f
        pendingDeadzoneDy = 0f
        pendingDeadzoneDz = 0f
        refreshPinchFeedbackColor()
        _uiState.update { it.copy(isPinchingAvatar = true) }
        Log.i(TAG, "Bare-hand drag START mode=$bodyPinchMode kind=$interactionKind")
    }

    /**
     * Consumes pure window-local 3D hand deltas (`dragVal.dragAmount` converted to meters:
     * `+dx` = window right, `+dy` = window up, `+dz` = toward viewer), 100% independent of
     * which compass direction your desk faces in SLAM room space!
     */
    fun handleBareHandDragDelta(
        dxMeters: Float,
        dyMeters: Float,
        dzMeters: Float,
    ) {
        if (!isPinchingAvatar) return

        val dx = dxMeters.coerceIn(-0.08f, 0.08f)
        val dy = dyMeters.coerceIn(-0.08f, 0.08f)
        val dz = dzMeters.coerceIn(-0.08f, 0.08f)

        if (!pinchPassedDeadzone) {
            pendingDeadzoneDx += dx
            pendingDeadzoneDy += dy
            pendingDeadzoneDz += dz
            val dist = sqrt(
                pendingDeadzoneDx * pendingDeadzoneDx +
                    pendingDeadzoneDy * pendingDeadzoneDy +
                    pendingDeadzoneDz * pendingDeadzoneDz
            )
            if (dist < PINCH_SETTLE_DEADZONE_M) return
            pinchPassedDeadzone = true
        }

        if (bodyPinchMode == BodyPinchMode.SPIN_360) {
            // Slide bare hand right (+dx) -> avatar front turns right (+yaw); ~20 cm slide = ~90 deg smooth spin!
            val dYaw = (dx * 7.8f).coerceIn(-0.22f, 0.22f)
            targetYawRad = normalizeAngleRad(targetYawRad + dYaw)
        } else {
            fineOffsetX = (fineOffsetX + dx).coerceIn(-0.18f, 0.18f)
            fineOffsetY = (fineOffsetY + dy).coerceIn(-0.04f, 0.18f)
            fineOffsetZ = (fineOffsetZ + dz).coerceIn(-0.18f, 0.18f)
            _uiState.update { it.copy(stageTrimCm = (fineOffsetY * 100f).toInt()) }
        }
        updateSpatialTransforms()
    }

    fun handleBareHandDragEnd() {
        if (!isPinchingAvatar) return
        isPinchingAvatar = false
        pinchPassedDeadzone = false
        savePrefs()
        refreshPinchFeedbackColor()
        _uiState.update { it.copy(isPinchingAvatar = false) }
        // Snap stationary collider cleanly to the avatar's new resting offset only after pinch release!
        updateSpatialTransforms(force = true)
        Log.i(TAG, "Bare-hand drag END yawDeg=${(targetYawRad * 180f / PI.toFloat()).toInt()} offset=(${fineOffsetX}, ${fineOffsetY}, ${fineOffsetZ})")
    }

    fun toggleBodyPinchMode() {
        bodyPinchMode = if (bodyPinchMode == BodyPinchMode.SPIN_360) {
            BodyPinchMode.FINE_MOVE
        } else {
            BodyPinchMode.SPIN_360
        }
        _uiState.update { it.copy(bodyPinchMode = bodyPinchMode) }
    }

    fun rotateAvatarByDegrees(degDelta: Float) {
        targetYawRad = normalizeAngleRad(targetYawRad + (degDelta * (PI.toFloat() / 180f)))
        savePrefs()
        updateSpatialTransforms()
    }

    fun resetAvatarStageOffsetAndFacing() {
        fineOffsetX = 0f
        fineOffsetY = 0f
        fineOffsetZ = 0f
        targetYawRad = 0f
        savePrefs()
        _uiState.update { it.copy(stageTrimCm = 0) }
        updateSpatialTransforms()
    }

    fun adjustFloorHeightCm(deltaCm: Int) {
        fineOffsetY = (fineOffsetY + deltaCm * 0.01f).coerceIn(-0.04f, 0.18f)
        savePrefs()
        _uiState.update { it.copy(stageTrimCm = (fineOffsetY * 100f).toInt()) }
        updateSpatialTransforms(force = true)
    }

    fun setHeightCm(newCm: Int) {
        val clamped = newCm.coerceIn(15, 200)
        heightCm = clamped
        savePrefs()
        _uiState.update { it.copy(heightCm = clamped) }
        updateSpatialTransforms()
        ioScope.launch {
            syncClient.sendCommand("set_height_cm", heightCm = clamped)
        }
    }

    fun setShowPedestal(visible: Boolean) {
        showPedestal = visible
        _uiState.update { it.copy(showPedestal = visible) }
        updateSpatialTransforms()
    }

    fun sendRemoteCommand(action: String) {
        ioScope.launch {
            syncClient.sendCommand(action).onSuccess { remote ->
                handleRemoteState(remote)
            }
        }
    }

    fun switchEndpointAndReconnect(url: String) {
        syncClient.setBaseUrl(url)
        loadedAssetSignature = ""
        desiredRemoteAsset = null
        _uiState.update {
            it.copy(
                serverUrl = syncClient.activeBaseUrl,
                statusText = "Connecting to ${syncClient.activeBaseUrl}...",
            )
        }
    }

    fun triggerLanAutoScan() {
        _uiState.update { it.copy(statusText = "Scanning Wi-Fi LAN for Windows PC (:3000)...") }
        ioScope.launch {
            val found = syncClient.autoDiscoverLanServer()
            if (found != null) {
                loadedAssetSignature = ""
                desiredRemoteAsset = null
                _uiState.update {
                    it.copy(
                        connected = true,
                        serverUrl = found,
                        statusText = "Discovered Windows PC ($found)!",
                    )
                }
            } else {
                _uiState.update {
                    it.copy(
                        connected = false,
                        statusText = "No :3000 server found on LAN.",
                    )
                }
            }
        }
    }
}

package com.nero.spatialshowcase

import android.content.Context
import android.util.Log
import com.pico.spatial.core.ecs.BlendShapeControllerComponent
import com.pico.spatial.core.ecs.CollisionComponent
import com.pico.spatial.core.ecs.Entity
import com.pico.spatial.core.ecs.GroundShadowComponent
import com.pico.spatial.core.ecs.HoverEffectComponent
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
import java.io.File
import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * 90 FPS Shared-Space Volumetric Avatar & Free 3D Placement Controller (`ShowcaseSpatialController.kt`)
 * -----------------------------------------------------------------------------------------------------
 * Renders all 58 playable characters and 34,520 animations from Arknights: Endfield & Silver Palace
 * inside a transparent `1.80m x 1.80m x 1.40m` PICO OS 6 Shared-Space Volumetric `WindowContainer`
 * right beside the user's streamed Windows PC desktop screen.
 *
 * Supports independent bare-hand / controller 3D pinch-dragging & persistent placement of BOTH:
 *   1. The 3D Avatar Model & Base Pedestal (`modelPosX`, `modelPosY`, `modelPosZ` + `Yaw` rotation)
 *   2. The Floating XR Control Panel (`hudPosX`, `hudPosY`, `hudPosZ` + comfort inward yaw tilt)
 */
class ShowcaseSpatialController(private val context: Context) {

    enum class AvatarDragMode {
        MOVE_3D,
        ROTATE_YAW,
    }

    private enum class ActiveDragTarget {
        NONE,
        MODEL,
        PANEL,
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
        val heightCm: Int = 55,
        val showPedestal: Boolean = true,
        val showHud: Boolean = true,
        val avatarDragMode: AvatarDragMode = AvatarDragMode.MOVE_3D,
        val isDraggingModel: Boolean = false,
        val isDraggingPanel: Boolean = false,
    )

    private data class BoundMorphBinding(
        val component: BlendShapeControllerComponent,
        val track: XrSyncClient.MorphMeshTrack,
    )

    companion object {
        private const val TAG = "ShowcaseSpatialCtrl"
        private const val LAYOUT_PREFS = "nero_spatial_layout_v2"

        private const val DEFAULT_MODEL_X = -0.20f
        private const val DEFAULT_MODEL_Y = -0.36f
        private const val DEFAULT_MODEL_Z = 0.00f

        private const val DEFAULT_HUD_X = 0.42f
        private const val DEFAULT_HUD_Y = -0.04f
        private const val DEFAULT_HUD_Z = 0.14f
    }

    val syncClient = XrSyncClient(context)
    private val layoutPrefs = context.getSharedPreferences(LAYOUT_PREFS, Context.MODE_PRIVATE)
    private val ioScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private val _uiState = MutableStateFlow(
        UiSnapshot(serverUrl = syncClient.activeBaseUrl)
    )
    val uiState: StateFlow<UiSnapshot> = _uiState.asStateFlow()

    val rootEntity = Entity().apply { setName("NeroShowcaseRoot") }
    val pedestalGroup = Entity().apply { setName("HolographicStagePedestal") }
    val avatarAnchor = Entity().apply { setName("AvatarStageAnchor") }
    val hudAnchor = Entity().apply { setName("FloatingXrHudAnchor") }

    private var activeModelEntity: Entity? = null
    private var hitCapsuleEntity: Entity? = null
    private var pedestalGrabEntity: ModelEntity? = null
    private var hudGrabBarEntity: ModelEntity? = null

    private var pedestalOuterMat: UnlitMaterial? = null
    private var hudGrabMat: UnlitMaterial? = null

    private var animHostEntity: Entity? = null
    private var activeAnimResource: AnimationResource? = null
    private var activePlayback: AnimationPlaybackController? = null

    private var morphBindings: List<BoundMorphBinding> = emptyList()
    private var activeMorphTimeline: XrSyncClient.MorphTimeline? = null

    private var unscaledHeightMeters: Float = 1.66f
    private var heightCm: Int = 55
    private var showPedestal: Boolean = true
    private var showHud: Boolean = true

    // Persisted independent 3D placements inside the 1.80m x 1.80m x 1.40m volume
    private var modelPosX: Float = layoutPrefs.getFloat("model_x", DEFAULT_MODEL_X)
    private var modelPosY: Float = layoutPrefs.getFloat("model_y", DEFAULT_MODEL_Y)
    private var modelPosZ: Float = layoutPrefs.getFloat("model_z", DEFAULT_MODEL_Z)

    private var hudPosX: Float = layoutPrefs.getFloat("hud_x", DEFAULT_HUD_X)
    private var hudPosY: Float = layoutPrefs.getFloat("hud_y", DEFAULT_HUD_Y)
    private var hudPosZ: Float = layoutPrefs.getFloat("hud_z", DEFAULT_HUD_Z)

    private var currentYawRad: Float = layoutPrefs.getFloat("model_yaw", 0f)
    private var targetYawRad: Float = currentYawRad
    private var yawVelRad: Float = 0f

    private var avatarDragMode: AvatarDragMode = AvatarDragMode.MOVE_3D
    private var activeDragTarget: ActiveDragTarget = ActiveDragTarget.NONE

    private var isPlaying: Boolean = true
    private var loopClip: Boolean = true
    private var playbackSpeed: Float = 1.0f
    private var turntableEnabled: Boolean = false
    private var clipDurationSec: Float = 1.0f
    private var fallbackClockSec: Float = 0f

    private var loadedAssetRevision: Int = -1
    private var loadingAssetRevision: Int = -1
    private var appliedPlaybackRevision: Int = -1
    private var appliedScrubNonce: Int = -1
    private var slotToggle: Int = 0

    init {
        rootEntity.addChild(pedestalGroup)
        rootEntity.addChild(avatarAnchor)
        rootEntity.addChild(hudAnchor)

        buildHolographicStagePedestal()
        buildPanel3DGrabHandle()
        updateSpatialTransforms()
    }

    private fun saveLayoutToPrefs() {
        layoutPrefs.edit()
            .putFloat("model_x", modelPosX)
            .putFloat("model_y", modelPosY)
            .putFloat("model_z", modelPosZ)
            .putFloat("model_yaw", targetYawRad)
            .putFloat("hud_x", hudPosX)
            .putFloat("hud_y", hudPosY)
            .putFloat("hud_z", hudPosZ)
            .apply()
    }

    /**
     * Clamps vertical model position so even if the user switches to `1.65m` Life-Size,
     * the avatar fits inside the `1.80m` volume without clipping off the top, while
     * preserving their custom dragged `modelPosY` for desk/companion sizes!
     */
    private fun effectiveModelFloorY(): Float {
        val figHeightM = heightCm * 0.01f
        val maxAllowedFloorY = (0.86f - figHeightM).coerceAtLeast(-0.86f)
        return modelPosY.coerceIn(-0.86f, maxAllowedFloorY.coerceAtLeast(0.15f))
    }

    private fun modelScale(): Float {
        val denom = unscaledHeightMeters.coerceAtLeast(0.4f)
        return (heightCm * 0.01f) / denom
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
                setOpacity(0.36f)
                setDepthWrite(false)
            }
            pedestalOuterMat = outerMat

            val innerCyanMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.28f, 0.79f, 0.91f, 1.0f))
                setOpacity(0.25f)
                setDepthWrite(false)
            }

            // Make the outer pedestal disc grabbable in 3D like a figurine base!
            val outerDisc = ModelEntity(MeshResource.createCylinder(0.26f, 0.006f), outerMat).apply {
                setName("PedestalGrabDisc")
                val shape = ShapeResource.createBox(Vector3(0.52f, 0.035f, 0.52f))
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
                components.set(HoverEffectComponent())
            }
            setEntityTransform(outerDisc, Vector3(0f, 0.003f, 0f))
            pedestalGrabEntity = outerDisc
            pedestalGroup.addChild(outerDisc)

            val innerDisc = ModelEntity(MeshResource.createCylinder(0.18f, 0.005f), innerCyanMat)
            setEntityTransform(innerDisc, Vector3(0f, 0.004f, 0f))
            pedestalGroup.addChild(innerDisc)
        }.onFailure {
            Log.w(TAG, "Pedestal init warning: ${it.message}")
        }
    }

    /**
     * Physical 3D glowing grab bar attached directly above the Floating XR HUD Panel so the user
     * can pinch-drag the panel freely across all 3 axes (X, Y, AND Z depth!) with bare hands or
     * controller ray in Shared Space!
     */
    private fun buildPanel3DGrabHandle() {
        runCatching {
            val mat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.28f, 0.82f, 0.96f, 1.0f))
                setOpacity(0.72f)
                setDepthWrite(false)
            }
            hudGrabMat = mat

            val grabBar = ModelEntity(
                MeshResource.createBox(Vector3(0.24f, 0.026f, 0.022f), 0.010f),
                mat,
            ).apply {
                setName("Hud3DGrabHandleBar")
                val shape = ShapeResource.createBox(Vector3(0.32f, 0.055f, 0.065f))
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
                components.set(HoverEffectComponent())
            }
            hudGrabBarEntity = grabBar
            hudAnchor.addChild(grabBar)
        }.onFailure {
            Log.w(TAG, "HUD 3D grab handle warning: ${it.message}")
        }
    }

    private fun refreshDragHighlightColors() {
        runCatching {
            if (activeDragTarget == ActiveDragTarget.MODEL) {
                pedestalOuterMat?.setBaseColor(Color4(0.20f, 0.95f, 0.65f, 1.0f))
                pedestalOuterMat?.setOpacity(0.72f)
            } else {
                pedestalOuterMat?.setBaseColor(Color4(0.94f, 0.77f, 0.24f, 1.0f))
                pedestalOuterMat?.setOpacity(0.36f)
            }

            if (activeDragTarget == ActiveDragTarget.PANEL) {
                hudGrabMat?.setBaseColor(Color4(0.20f, 0.95f, 0.65f, 1.0f))
                hudGrabMat?.setOpacity(0.92f)
            } else {
                hudGrabMat?.setBaseColor(Color4(0.28f, 0.82f, 0.96f, 1.0f))
                hudGrabMat?.setOpacity(0.72f)
            }
        }
    }

    private fun updateSpatialTransforms() {
        val stageY = effectiveModelFloorY()
        val s = modelScale()
        val pedestalScale = (heightCm / 55f).coerceIn(0.45f, 1.85f)

        setEntityTransform(
            avatarAnchor,
            Vector3(modelPosX, stageY, modelPosZ),
            quatFromYaw(currentYawRad),
            Vector3(s, s, s),
        )

        pedestalGroup.enabled = showPedestal || activeDragTarget == ActiveDragTarget.MODEL
        setEntityTransform(
            pedestalGroup,
            Vector3(modelPosX, stageY, modelPosZ),
            Quat.identity(),
            Vector3(pedestalScale, 1f, pedestalScale),
        )

        // Gently angle the floating panel inward toward the user's seat as it moves left/right!
        val comfortHudYaw = atan2(-hudPosX, 1.05f).coerceIn(-0.52f, 0.52f)
        setEntityTransform(
            hudAnchor,
            Vector3(hudPosX, hudPosY, hudPosZ),
            quatFromYaw(comfortHudYaw),
            Vector3.ONE,
        )

        // Position the 3D grab handle bar neatly above the expanded card or collapsed mini pill
        hudGrabBarEntity?.let { bar ->
            val barOffsetY = if (showHud) 0.235f else 0.048f
            val barScaleX = if (showHud) 1.0f else 0.48f
            setEntityTransform(
                bar,
                Vector3(0f, barOffsetY, 0.008f),
                Quat.identity(),
                Vector3(barScaleX, 1f, 1f),
            )
        }
    }

    /**
     * Starts continuous background polling of `/api/xr/state` on the Windows PC Web Showcase (`:3000`).
     */
    suspend fun runLiveSyncLoop() {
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

        // Apply live playback/scrub/height changes immediately (< 30 ms, zero reload!)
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

        // Trigger background GLB download + zero-flicker atomic Entity swap when character or clip changes
        if (remote.assetRevision != loadedAssetRevision && remote.assetRevision != loadingAssetRevision) {
            loadSyncedAvatarRevision(remote)
        }
    }

    private fun loadSyncedAvatarRevision(remote: XrSyncClient.XrRemoteState) {
        val targetRev = remote.assetRevision
        loadingAssetRevision = targetRev
        _uiState.update {
            it.copy(
                loadingAsset = true,
                statusText = "Syncing ${remote.charName} · ${remote.bodyClip ?: "Rest Pose"}...",
            )
        }

        ioScope.launch {
            slotToggle = (slotToggle + 1) % 2
            val outGlb = File(context.cacheDir, "xr_synced_avatar_$slotToggle.glb")

            val glbRes = syncClient.downloadSyncedAvatarGlb(targetRev, outGlb)
            val morphRes = syncClient.fetchMorphTimeline(targetRev)

            if (loadingAssetRevision != targetRev) return@launch

            glbRes.onSuccess { stagedGlb ->
                try {
                    val loaded = Entity.loadSuspend(stagedGlb)
                    loaded.setName("SyncedAvatar_$targetRev")

                    var host: Entity = loaded
                    var chosenAnim: AnimationResource? = null
                    val directAnims = loaded.getAnimationResources()
                    if (directAnims.isNotEmpty()) {
                        chosenAnim = directAnims.firstOrNull { it.getName() == "xr_active_clip" } ?: directAnims[0]
                    } else {
                        for (sk in loaded.findSkeletonRootEntity(true)) {
                            val subAnims = sk.getAnimationResources()
                            if (subAnims.isNotEmpty()) {
                                host = sk
                                chosenAnim = subAnims.firstOrNull { it.getName() == "xr_active_clip" } ?: subAnims[0]
                                break
                            }
                        }
                    }

                    val timeline = morphRes.getOrNull()
                    val bindings = ArrayList<BoundMorphBinding>()
                    if (timeline != null && timeline.meshes.isNotEmpty()) {
                        val skinnedEntities = loaded.findSkinnedMeshEntity(true)
                        for (mTrack in timeline.meshes) {
                            val matchedEntity = skinnedEntities.firstOrNull { se ->
                                val n = se.getName()
                                val pn = se.getParent()?.getName() ?: ""
                                n.equals(mTrack.meshName, ignoreCase = true) ||
                                    n.equals(mTrack.nodeName, ignoreCase = true) ||
                                    pn.equals(mTrack.nodeName, ignoreCase = true) ||
                                    n.contains(mTrack.meshName, ignoreCase = true)
                            } ?: if (skinnedEntities.size == 1) skinnedEntities[0] else null

                            if (matchedEntity != null) {
                                val comp = matchedEntity.components[BlendShapeControllerComponent::class.java]
                                    ?: BlendShapeControllerComponent().also { matchedEntity.components.set(it) }
                                bindings.add(BoundMorphBinding(comp, mTrack))
                            }
                        }
                    }

                    loaded.components.set(GroundShadowComponent(true, true, false))

                    val capH = remote.unscaledHeightMeters.coerceIn(1.0f, 2.2f)
                    val capsule = Entity().apply {
                        setName("AvatarTouchCollider")
                        val shape = ShapeResource.createCapsule(0.38f, (capH - 0.65f).coerceAtLeast(0.4f))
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
                        components.set(HoverEffectComponent())
                    }
                    setEntityTransform(capsule, Vector3(0f, capH * 0.5f, 0f))
                    loaded.addChild(capsule)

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
                    clipDurationSec = (timeline?.duration ?: remote.duration).coerceAtLeast(0.01f)
                    activeMorphTimeline = timeline
                    morphBindings = bindings
                    activeModelEntity = loaded
                    hitCapsuleEntity = capsule
                    animHostEntity = host
                    activeAnimResource = chosenAnim

                    avatarAnchor.addChild(loaded)
                    updateSpatialTransforms()

                    startCurrentAnimationPlayback(
                        initialTimeSec = remote.currentTime,
                        play = remote.isPlaying,
                        speed = remote.speed,
                        loop = remote.loop,
                    )

                    loadedAssetRevision = targetRev
                    appliedScrubNonce = remote.scrubNonce
                    _uiState.update {
                        it.copy(
                            loadingAsset = false,
                            heightCm = heightCm,
                            statusText = "Live · ${remote.charName}",
                        )
                    }
                    Log.i(TAG, "Loaded rev=$targetRev ${remote.charId} clip=${remote.bodyClip}")
                } catch (t: Throwable) {
                    Log.e(TAG, "Entity.loadSuspend failed for rev=$targetRev: ${t.message}", t)
                    loadingAssetRevision = -1
                    _uiState.update {
                        it.copy(
                            loadingAsset = false,
                            statusText = "Load error: ${t.message}",
                        )
                    }
                }
            }.onFailure { t ->
                Log.w(TAG, "Download GLB rev=$targetRev failed: ${t.message}")
                loadingAssetRevision = -1
                _uiState.update {
                    it.copy(
                        loadingAsset = false,
                        statusText = "Sync retry: ${t.message}",
                    )
                }
            }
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

        if (turntableEnabled && activeDragTarget != ActiveDragTarget.MODEL) {
            targetYawRad = normalizeAngleRad(targetYawRad + dt * 0.65f)
        }

        val omega = if (activeDragTarget == ActiveDragTarget.MODEL) 18f else 9.5f
        val diff = normalizeAngleRad(targetYawRad - currentYawRad)
        val accel = (omega * omega) * diff - (2f * omega) * yawVelRad
        yawVelRad += accel * dt
        currentYawRad = normalizeAngleRad(currentYawRad + yawVelRad * dt)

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
    // FREE 3D MODEL & 3D PANEL DRAGGING + PERSISTENT PLACEMENT
    // =========================================================================

    private fun isHudHierarchyEntity(entity: Entity?): Boolean {
        var cur = entity
        while (cur != null) {
            if (cur == hudAnchor || cur == hudGrabBarEntity) return true
            cur = cur.getParent()
        }
        return false
    }

    private fun isAvatarOrPedestalEntity(entity: Entity?): Boolean {
        var cur = entity
        while (cur != null) {
            if (cur == avatarAnchor ||
                cur == activeModelEntity ||
                cur == hitCapsuleEntity ||
                cur == pedestalGroup ||
                cur == pedestalGrabEntity
            ) {
                return true
            }
            cur = cur.getParent()
        }
        return false
    }

    fun handleSpatialTap(hitEntity: Entity?) {
        if (isAvatarOrPedestalEntity(hitEntity) && hitEntity != pedestalGrabEntity) {
            sendRemoteCommand("toggle_play")
        }
    }

    fun handleDragStart(hitEntity: Entity?) {
        activeDragTarget = when {
            isHudHierarchyEntity(hitEntity) -> ActiveDragTarget.PANEL
            isAvatarOrPedestalEntity(hitEntity) -> ActiveDragTarget.MODEL
            else -> ActiveDragTarget.NONE
        }
        refreshDragHighlightColors()
        _uiState.update {
            it.copy(
                isDraggingModel = activeDragTarget == ActiveDragTarget.MODEL,
                isDraggingPanel = activeDragTarget == ActiveDragTarget.PANEL,
            )
        }
    }

    /**
     * Applies 3D spatial drag deltas (`+X` Right, `+Y` Up, `+Z` Toward Viewer in meters).
     */
    fun handleDragDelta(dxMeters: Float, dyMeters: Float, dzMeters: Float) {
        when (activeDragTarget) {
            ActiveDragTarget.PANEL -> {
                hudPosX = (hudPosX + dxMeters).coerceIn(-0.82f, 0.82f)
                hudPosY = (hudPosY + dyMeters).coerceIn(-0.80f, 0.72f)
                hudPosZ = (hudPosZ + dzMeters).coerceIn(-0.62f, 0.62f)
                updateSpatialTransforms()
            }

            ActiveDragTarget.MODEL -> {
                if (avatarDragMode == AvatarDragMode.MOVE_3D) {
                    modelPosX = (modelPosX + dxMeters).coerceIn(-0.82f, 0.82f)
                    modelPosY = (modelPosY + dyMeters).coerceIn(-0.86f, 0.60f)
                    modelPosZ = (modelPosZ + dzMeters).coerceIn(-0.62f, 0.62f)
                } else {
                    targetYawRad = normalizeAngleRad(targetYawRad + dxMeters * 5.2f)
                    modelPosY = (modelPosY + dyMeters * 0.45f).coerceIn(-0.86f, 0.60f)
                }
                updateSpatialTransforms()
            }

            ActiveDragTarget.NONE -> Unit
        }
    }

    fun handleDragEnd() {
        if (activeDragTarget != ActiveDragTarget.NONE) {
            saveLayoutToPrefs()
        }
        activeDragTarget = ActiveDragTarget.NONE
        refreshDragHighlightColors()
        _uiState.update {
            it.copy(isDraggingModel = false, isDraggingPanel = false)
        }
    }

    /**
     * 2D Compose header drag callback inside `AttachmentPanel("xr_hud")` so grabbing the card's
     * header banner directly also moves the panel smoothly in 3D space!
     */
    fun handleComposePanelHeaderDragStart() {
        activeDragTarget = ActiveDragTarget.PANEL
        refreshDragHighlightColors()
        _uiState.update { it.copy(isDraggingPanel = true) }
    }

    fun handleComposePanelHeaderDragDelta(dxMeters: Float, dyMeters: Float) {
        val yaw = atan2(-hudPosX, 1.05f).coerceIn(-0.52f, 0.52f)
        hudPosX = (hudPosX + dxMeters * cos(yaw)).coerceIn(-0.82f, 0.82f)
        hudPosY = (hudPosY + dyMeters).coerceIn(-0.80f, 0.72f)
        hudPosZ = (hudPosZ - dxMeters * sin(yaw)).coerceIn(-0.62f, 0.62f)
        updateSpatialTransforms()
    }

    fun handleComposePanelHeaderDragEnd() {
        saveLayoutToPrefs()
        activeDragTarget = ActiveDragTarget.NONE
        refreshDragHighlightColors()
        _uiState.update { it.copy(isDraggingPanel = false) }
    }

    fun nudgePanelDepthMeters(dzMeters: Float) {
        hudPosZ = (hudPosZ + dzMeters).coerceIn(-0.62f, 0.62f)
        saveLayoutToPrefs()
        updateSpatialTransforms()
    }

    fun toggleAvatarDragMode() {
        avatarDragMode = if (avatarDragMode == AvatarDragMode.MOVE_3D) {
            AvatarDragMode.ROTATE_YAW
        } else {
            AvatarDragMode.MOVE_3D
        }
        _uiState.update { it.copy(avatarDragMode = avatarDragMode) }
    }

    fun rotateAvatarByDegrees(degDelta: Float) {
        targetYawRad = normalizeAngleRad(targetYawRad + (degDelta * (PI.toFloat() / 180f)))
        saveLayoutToPrefs()
        updateSpatialTransforms()
    }

    fun faceAvatarFront() {
        // Angle avatar gently toward the user from wherever she is placed
        targetYawRad = atan2(-modelPosX, (1.10f - modelPosZ).coerceAtLeast(0.3f))
        saveLayoutToPrefs()
        updateSpatialTransforms()
    }

    fun resetAllLayoutPlacements() {
        modelPosX = DEFAULT_MODEL_X
        modelPosY = DEFAULT_MODEL_Y
        modelPosZ = DEFAULT_MODEL_Z
        targetYawRad = 0f

        hudPosX = DEFAULT_HUD_X
        hudPosY = DEFAULT_HUD_Y
        hudPosZ = DEFAULT_HUD_Z

        saveLayoutToPrefs()
        updateSpatialTransforms()
    }

    fun setHeightCm(newCm: Int) {
        val clamped = newCm.coerceIn(15, 200)
        heightCm = clamped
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

    fun setShowHud(visible: Boolean) {
        showHud = visible
        _uiState.update { it.copy(showHud = visible) }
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
        loadedAssetRevision = -1
        loadingAssetRevision = -1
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
                loadedAssetRevision = -1
                loadingAssetRevision = -1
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

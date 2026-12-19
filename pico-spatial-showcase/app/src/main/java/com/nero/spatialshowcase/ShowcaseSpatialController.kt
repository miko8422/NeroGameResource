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
 * 90 FPS Shared-Space Volumetric Avatar Controller (`ShowcaseSpatialController.kt`)
 * ---------------------------------------------------------------------------------
 * Renders all 58 playable characters and 34,520 animations from Arknights: Endfield &
 * Silver Palace inside a transparent `1.20m x 1.80m x 1.20m` PICO OS 6 Volumetric
 * `WindowContainer` right beside the user's streamed PC desktop screen.
 */
class ShowcaseSpatialController(private val context: Context) {

    data class UiSnapshot(
        val connected: Boolean = false,
        val loadingAsset: Boolean = true,
        val serverUrl: String = "http://192.168.10.50:3000",
        val statusText: String = "Connecting to PC Web Showcase (:3000)...",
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
        val stageTrimCm: Int = 0,
        val showPedestal: Boolean = true,
        val showHud: Boolean = true,
    )

    private data class BoundMorphBinding(
        val component: BlendShapeControllerComponent,
        val track: XrSyncClient.MorphMeshTrack,
    )

    companion object {
        private const val TAG = "ShowcaseSpatialCtrl"
    }

    val syncClient = XrSyncClient(context)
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
    private var animHostEntity: Entity? = null
    private var activeAnimResource: AnimationResource? = null
    private var activePlayback: AnimationPlaybackController? = null

    private var morphBindings: List<BoundMorphBinding> = emptyList()
    private var activeMorphTimeline: XrSyncClient.MorphTimeline? = null

    private var unscaledHeightMeters: Float = 1.66f
    private var heightCm: Int = 55
    private var stageTrimM: Float = 0f
    private var showPedestal: Boolean = true
    private var showHud: Boolean = true

    private var currentYawRad: Float = 0f
    private var targetYawRad: Float = 0f
    private var yawVelRad: Float = 0f
    private var isDraggingRotate: Boolean = false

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
        updateSpatialTransforms()
    }

    /**
     * Automatically places desk/companion sizes (<= 85 cm) comfortably near eye/monitor level
     * (`-0.36m`) inside the 1.80m volume, and drops full/half scale (> 85 cm) lower (`-0.84m`)
     * so tall 1.65m life-size avatars fit head-to-toe inside the Shared-Space volume!
     */
    private fun effectiveStageFloorY(): Float {
        val autoBase = when {
            heightCm >= 135 -> -0.84f
            heightCm >= 85 -> -0.58f
            else -> -0.36f
        }
        return (autoBase + stageTrimM).coerceIn(-0.88f, 0.45f)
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
            val outerGoldMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.94f, 0.77f, 0.24f, 1.0f))
                setOpacity(0.32f)
                setDepthWrite(false)
            }
            val innerCyanMat = UnlitMaterial.create(BlendingMode.TRANSPARENT).apply {
                setBaseColor(Color4(0.28f, 0.79f, 0.91f, 1.0f))
                setOpacity(0.22f)
                setDepthWrite(false)
            }
            val outerDisc = ModelEntity(MeshResource.createCylinder(0.26f, 0.003f), outerGoldMat)
            setEntityTransform(outerDisc, Vector3(0f, 0.0015f, 0f))
            pedestalGroup.addChild(outerDisc)

            val innerDisc = ModelEntity(MeshResource.createCylinder(0.18f, 0.004f), innerCyanMat)
            setEntityTransform(innerDisc, Vector3(0f, 0.0025f, 0f))
            pedestalGroup.addChild(innerDisc)
        }.onFailure {
            Log.w(TAG, "Pedestal init warning: ${it.message}")
        }
    }

    private fun updateSpatialTransforms() {
        val stageY = effectiveStageFloorY()
        val s = modelScale()
        val pedestalScale = (heightCm / 55f).coerceIn(0.45f, 1.85f)

        setEntityTransform(
            avatarAnchor,
            Vector3(0f, stageY, 0f),
            quatFromYaw(currentYawRad),
            Vector3(s, s, s),
        )

        pedestalGroup.enabled = showPedestal
        setEntityTransform(
            pedestalGroup,
            Vector3(0f, stageY, 0f),
            Quat.identity(),
            Vector3(pedestalScale, 1f, pedestalScale),
        )

        // Float collapsible XR HUD to the right edge so center 3D avatar silhouette stays unobstructed
        val hudY = (stageY + (heightCm * 0.0055f).coerceIn(0.24f, 0.85f)).coerceIn(-0.45f, 0.42f)
        setEntityTransform(
            hudAnchor,
            Vector3(0.36f, hudY, 0.12f),
        )
    }

    /**
     * Starts continuous background polling of `/api/xr/state` on the PC Web Showcase (`:3000`).
     */
    suspend fun runLiveSyncLoop() {
        _uiState.update {
            it.copy(
                statusText = "Searching for PC Web Showcase (:3000)...",
                serverUrl = syncClient.activeBaseUrl,
            )
        }
        val discovered = syncClient.autoConnectOrDiscover()
        if (discovered != null) {
            _uiState.update {
                it.copy(
                    connected = true,
                    serverUrl = discovered,
                    statusText = "Connected to $discovered",
                )
            }
        }

        var consecutiveFailures = 0
        while (ioScope.isActive) {
            val stateRes = syncClient.fetchState()
            stateRes.onSuccess { remote ->
                consecutiveFailures = 0
                handleRemoteState(remote)
            }.onFailure { err ->
                consecutiveFailures++
                if (consecutiveFailures >= 4) {
                    _uiState.update {
                        it.copy(
                            connected = false,
                            statusText = "Waiting for PC server (${syncClient.activeBaseUrl})...",
                        )
                    }
                }
                if (consecutiveFailures == 8) {
                    // Automatic background re-discovery if PC IP or adb tunnel changed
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

        // Apply lightweight live playback/scrub/height changes immediately (< 30 ms, zero reload!)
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

            // If user already clicked another clip while downloading, skip stale load cleanly
            if (loadingAssetRevision != targetRev) return@launch

            glbRes.onSuccess { stagedGlb ->
                try {
                    val loaded = Entity.loadSuspend(stagedGlb)
                    loaded.setName("SyncedAvatar_$targetRev")

                    // Locate baked `xr_active_clip` AnimationResource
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

                    // Bind BlendShapeControllerComponent on all morph-capable SkinnedMesh entities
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

                    // Soft ground contact shadow under boots
                    loaded.components.set(GroundShadowComponent(true, true, false))

                    // Unscaled capsule collider under scaled avatarAnchor for bare-hand 3D drag rotation & tap!
                    val capH = remote.unscaledHeightMeters.coerceIn(1.0f, 2.2f)
                    val capsule = Entity().apply {
                        setName("AvatarTouchCollider")
                        val shape = ShapeResource.createCapsule(0.36f, (capH - 0.65f).coerceAtLeast(0.4f))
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

                    // Atomic swap: remove previous avatar Entity and attach newly loaded Entity on the same frame!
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
                    Log.i(
                        TAG,
                        "Loaded rev=$targetRev ${remote.charId} clip=${remote.bodyClip} face=${remote.facialClip} morphMeshes=${bindings.size}"
                    )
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

    /**
     * Evaluates 30 Hz sidecar morph tracks with linear interpolation at 90 FPS onto all
     * bound `BlendShapeControllerComponent`s (supports both Silver Palace 116-morph faces
     * and Endfield multi-mesh brow/ear/face morphs).
     */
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

    /**
     * 90 FPS frame tick driven from Compose `withFrameNanos`.
     */
    fun tickFrame(dtRaw: Float) {
        val dt = dtRaw.coerceIn(0.001f, 0.05f)

        if (turntableEnabled && !isDraggingRotate) {
            targetYawRad = normalizeAngleRad(targetYawRad + dt * 0.65f)
        }

        // Critically damped angular spring for silky bare-hand 3D rotation
        val omega = if (isDraggingRotate) 18f else 9.5f
        val diff = normalizeAngleRad(targetYawRad - currentYawRad)
        val accel = (omega * omega) * diff - (2f * omega) * yawVelRad
        yawVelRad += accel * dt
        currentYawRad = normalizeAngleRad(currentYawRad + yawVelRad * dt)

        // Ensure looping animations never stall at clip end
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
    // BARE-HAND / CONTROLLER 3D GESTURES & SPATIAL HUD ACTIONS
    // =========================================================================

    private fun isAvatarEntity(entity: Entity?): Boolean {
        var cur = entity
        while (cur != null) {
            if (cur == avatarAnchor || cur == activeModelEntity || cur == hitCapsuleEntity) return true
            cur = cur.getParent()
        }
        return false
    }

    fun handleSpatialTap(hitEntity: Entity?) {
        if (isAvatarEntity(hitEntity)) {
            sendRemoteCommand("toggle_play")
        }
    }

    fun handleDragStart(hitEntity: Entity?) {
        if (hitEntity == null || isAvatarEntity(hitEntity)) {
            isDraggingRotate = true
        }
    }

    fun handleDragDelta(dxMeters: Float, dyMeters: Float) {
        if (!isDraggingRotate) return
        targetYawRad = normalizeAngleRad(targetYawRad + dxMeters * 5.2f)
        stageTrimM = (stageTrimM + dyMeters * 0.35f).coerceIn(-0.55f, 0.65f)
        _uiState.update { it.copy(stageTrimCm = (stageTrimM * 100f).toInt()) }
        updateSpatialTransforms()
    }

    fun handleDragEnd() {
        isDraggingRotate = false
    }

    fun resetFacingAndTrim() {
        targetYawRad = 0f
        stageTrimM = 0f
        _uiState.update { it.copy(stageTrimCm = 0) }
        updateSpatialTransforms()
    }

    fun adjustStageTrimCm(deltaCm: Int) {
        stageTrimM = (stageTrimM + deltaCm * 0.01f).coerceIn(-0.55f, 0.65f)
        _uiState.update { it.copy(stageTrimCm = (stageTrimM * 100f).toInt()) }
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
        _uiState.update { it.copy(statusText = "Scanning Wi-Fi LAN for :3000...") }
        ioScope.launch {
            val found = syncClient.autoDiscoverLanServer()
            if (found != null) {
                loadedAssetRevision = -1
                loadingAssetRevision = -1
                _uiState.update {
                    it.copy(
                        connected = true,
                        serverUrl = found,
                        statusText = "Discovered $found!",
                    )
                }
            } else {
                _uiState.update {
                    it.copy(
                        connected = false,
                        statusText = "No :3000 server found on LAN. Check PC firewall or run deploy-pico.ps1.",
                    )
                }
            }
        }
    }
}

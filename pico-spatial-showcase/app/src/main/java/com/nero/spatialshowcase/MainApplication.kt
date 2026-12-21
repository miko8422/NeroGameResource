package com.nero.spatialshowcase

import android.app.Application
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.pico.spatial.core.ecs.AttachmentPanelComponent
import com.pico.spatial.core.ecs.TransformComponent
import com.pico.spatial.core.math.Vector3
import com.pico.spatial.ui.design.Button
import com.pico.spatial.ui.design.PicoTheme
import com.pico.spatial.ui.design.Switch
import com.pico.spatial.ui.design.Text
import com.pico.spatial.ui.design.defaultColorScheme
import com.pico.spatial.ui.foundation.content.AttachmentPanelStyle
import com.pico.spatial.ui.foundation.content.SpatialView
import com.pico.spatial.ui.foundation.dsl.Form
import com.pico.spatial.ui.foundation.dsl.Placement
import com.pico.spatial.ui.foundation.dsl.VolumeAlignment
import com.pico.spatial.ui.foundation.dsl.WindowContainer
import com.pico.spatial.ui.foundation.dsl.WindowContainerSize
import com.pico.spatial.ui.foundation.dsl.launch
import com.pico.spatial.ui.foundation.gesture.TargetEntity
import com.pico.spatial.ui.foundation.gesture.detectSpatialDragGesture
import com.pico.spatial.ui.foundation.gesture.detectSpatialTapGesture
import com.pico.spatial.ui.foundation.layout.Box3D
import com.pico.spatial.ui.foundation.layout.requiredDepth
import com.pico.spatial.ui.platform.LengthUnit
import com.pico.spatial.ui.platform.Material
import com.pico.spatial.ui.platform.containers.openWindowContainer
import com.pico.spatial.ui.platform.resize.CaptionBarType
import com.pico.spatial.ui.platform.resize.ContainerResizeType
import com.pico.spatial.ui.platform.resize.VolumeBasePanelType
import kotlinx.coroutines.isActive

/**
 * Bare-Hand Dual-Window Shared-Space Application (`MainApplication.kt`)
 * ---------------------------------------------------------------------
 * Splits the 3D Avatar and the Control Panel into **two independent native PICO OS 6
 * Shared-Space `WindowContainer`s** — BOTH equipped with PICO OS 6's native C++
 * Bare-Hand Gaze+Pinch Window Grab Bars (`CaptionBarType.Default`):
 *
 *   1. `NeroAvatarShowcaseVolume` (`Form.Volumetric`, `1.00m x 1.75m x 1.00m`, transparent):
 *      - Pure 3D stereoscopic character stage with PICO's native bare-hand grab bar right
 *        below the pedestal — pinch the PICO bar to place the 3D Avatar anywhere in your room!
 *      - Pinch & slide left/right directly on the 3D Avatar to spin her 360° smoothly!
 *
 *   2. `NeroControlPanelWindow` (`Form.Planar`, `460dp x 520dp` Spatial Glass Window):
 *      - Independent native PICO OS 6 2D window with its own PICO bare-hand grab bar —
 *        pinch its bottom bar to drag & tilt the Control Panel anywhere comfortable
 *        (within arm's reach for direct finger poking, or tucked beside your PC stream)!
 */
class MainApplication : Application() {

    val sharedController: ShowcaseSpatialController by lazy {
        ShowcaseSpatialController(applicationContext)
    }

    override fun onCreate() {
        super.onCreate()

        launch {
            // Window #1: Compact Desk-Sized 3D Stereoscopic Avatar Volumetric Window (0.46m x 0.54m x 0.46m for 35cm figurine!)
            WindowContainer(
                id = "NeroAvatarShowcaseVolume",
                form = Form.Volumetric,
                properties = {
                    defaultSize = WindowContainerSize(0.46f, 0.54f, 0.46f, LengthUnit.Meters)
                    resizeType = ContainerResizeType.Automatic
                    enableMaterialBackground = false
                    volumeAlignment = VolumeAlignment.Gravity
                    defaultVolumeBasePanelType = VolumeBasePanelType.Default
                    defaultCaptionBarType = CaptionBarType.Default
                },
            ) {
                PicoTheme(colorScheme = defaultColorScheme()) {
                    AvatarVolumetricStage(controller = sharedController)
                }
            }

            // Window #2: Independent Native PICO OS 6 2D Spatial Control Panel Window!
            WindowContainer(
                id = "NeroControlPanelWindow",
                form = Form.Planar,
                properties = {
                    defaultSize = WindowContainerSize(460.dp, 520.dp, 0.dp)
                    defaultCaptionBarType = CaptionBarType.Default
                    placement = {
                        containers.firstOrNull()?.let { Placement.right(it, 18.dp) } ?: Placement.none()
                    }
                },
            ) {
                PicoTheme(colorScheme = defaultColorScheme()) {
                    IndependentControlPanelWindow(controller = sharedController)
                }
            }
        }
    }

    companion object {
        const val PANEL_WINDOW_ID = "NeroControlPanelWindow"
    }
}

@Composable
fun AvatarVolumetricStage(controller: ShowcaseSpatialController) {
    val context = LocalContext.current
    val density = LocalDensity.current
    val ui by controller.uiState.collectAsState()

    // Start background PC sync loop & auto-open the independent Planar Control Panel beside the 3D Avatar!
    LaunchedEffect(controller) {
        controller.ensureSyncLoopRunning()
        runCatching {
            context.openWindowContainer(MainApplication.PANEL_WINDOW_ID)
        }
    }

    // 90 FPS ECS animation, critically-damped yaw spring & 116-morph facial interpolation loop
    LaunchedEffect(controller) {
        var lastNanos = 0L
        while (isActive) {
            withFrameNanos { now ->
                val dt = if (lastNanos == 0L) (1f / 90f) else ((now - lastNanos) * 1e-9f)
                lastNanos = now
                controller.tickFrame(dt)
            }
        }
    }

    val pxToMeters = remember(density) {
        val pxPerDp = density.density.coerceAtLeast(1f)
        1f / (1000f * pxPerDp)
    }

    Box3D(
        modifier = Modifier
            .fillMaxSize()
            .requiredDepth(460.dp),
    ) {
        SpatialView(
            modifier = Modifier
                .fillMaxSize()
                .requiredDepth(460.dp)
                .pointerInput(controller) {
                    detectSpatialTapGesture(context, TargetEntity.any()) {
                        controller.handleAvatarTap()
                    }
                }
                .pointerInput(controller) {
                    detectSpatialDragGesture(
                        context = context,
                        targetedToEntity = TargetEntity.any(),
                        onDragStart = { _, dragVal ->
                            val raw = dragVal.inputDevicePose.rawPosition
                            controller.handleBareHandDragStart(raw.x, raw.y, raw.z)
                        },
                        onDragEnd = {
                            controller.handleBareHandDragEnd()
                        },
                        onDragCancel = {
                            controller.handleBareHandDragEnd()
                        },
                        onDrag = { dragVal ->
                            val raw = dragVal.inputDevicePose.rawPosition
                            val d = dragVal.dragAmount
                            controller.handleBareHandDragDelta(
                                rawHandX = raw.x,
                                rawHandY = raw.y,
                                rawHandZ = raw.z,
                                fallbackDxMeters = d.x * pxToMeters,
                                fallbackDyMeters = d.y * pxToMeters,
                                fallbackDzMeters = d.z * pxToMeters,
                            )
                        },
                    )
                },
            initial = { content, attachments ->
                content.addEntity(controller.rootEntity)

                attachments.entity("recall_pill")?.let { panel ->
                    panel.components[TransformComponent::class.java]?.setPosition(Vector3.ZERO)
                    controller.recallPillAnchor.addChild(panel)
                }
            },
            attachments = {
                AttachmentPanel(
                    id = "recall_pill",
                    style = AttachmentPanelStyle(backgroundMaterial = Material.None),
                    alignment = AttachmentPanelComponent.Alignment.CENTER,
                ) {
                    // Only show tiny recall pill above avatar if user closed the Planar Control Panel window!
                    if (!ui.controlPanelOpen) {
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(18.dp))
                                .background(Color(0xCC101622))
                                .border(1.dp, Color(0x99F0C43E), RoundedCornerShape(18.dp))
                                .padding(5.dp),
                        ) {
                            Button(
                                onClick = {
                                    runCatching {
                                        context.openWindowContainer(MainApplication.PANEL_WINDOW_ID)
                                    }
                                },
                            ) {
                                Text("🎛 Open Control Panel", fontSize = 12.sp, color = Color(0xFFFDE68A))
                            }
                        }
                    }
                }
            },
        )
    }
}

@Composable
fun IndependentControlPanelWindow(controller: ShowcaseSpatialController) {
    val ui by controller.uiState.collectAsState()

    DisposableEffect(controller) {
        controller.setControlPanelOpenState(true)
        onDispose {
            controller.setControlPanelOpenState(false)
        }
    }

    val statusColor = if (ui.connected) Color(0xFF34D399) else Color(0xFFFBBF24)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xF20F141E))
            .border(1.5.dp, Color(0x66F0C43E), RoundedCornerShape(20.dp))
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // Header + Bare-Hand Tip Banner
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "NERO 3D AVATAR XR · ${ui.gameTitle.uppercase()}",
                    color = Color(0xFFF0C43E),
                    fontSize = 14.sp,
                )
                Text(
                    text = "${if (ui.connected) "● LIVE FROM WINDOWS PC" else "○ CONNECTING"} · ${ui.serverUrl.removePrefix("http://")}",
                    color = statusColor,
                    fontSize = 11.sp,
                )
            }
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(10.dp))
                    .background(Color(0x3310B981))
                    .padding(horizontal = 8.dp, vertical = 4.dp),
            ) {
                Text(
                    text = if (ui.pcMasterActive) "💻 PC Master" else "Wi-Fi Sync",
                    color = Color(0xFF6EE7B7),
                    fontSize = 11.sp,
                )
            }
        }

        // Bare-Hand Ergonomics Hint
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(Color(0x3338BDF8))
                .padding(horizontal = 10.dp, vertical = 6.dp),
        ) {
            Text(
                text = "🖐 Bare Hands: Pinch the PICO white bottom bar beneath either this Panel or the 3D Avatar to drag & place them anywhere in your room! Pinch & slide on the 3D Avatar to spin 360°.",
                color = Color(0xFFE0F2FE),
                fontSize = 11.sp,
            )
        }

        // Active Character + Motion + Facial Layer Info
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(Color(0xAA19202E))
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Text(
                text = "${ui.charName} (${ui.charId})",
                color = Color.White,
                fontSize = 16.sp,
            )
            Text(
                text = "Motion: ${ui.bodyClip}",
                color = Color(0xFF48C9E8),
                fontSize = 12.sp,
            )
            if (!ui.facialClip.isNullOrBlank()) {
                Text(
                    text = "Face Layer: ${ui.facialClip}",
                    color = Color(0xFFF472B6),
                    fontSize = 11.sp,
                )
            }
            if (ui.loadingAsset) {
                Text(
                    text = ui.statusText,
                    color = Color(0xFFFDE68A),
                    fontSize = 11.sp,
                )
            }
        }

        // Compact Desk-Stage Physical 3D Height Presets (Default = 35 cm)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("3D Size: ${ui.heightCm} cm", color = Color.White, fontSize = 13.sp)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { controller.setHeightCm(25) }) {
                    Text("25cm", fontSize = 12.sp)
                }
                Button(onClick = { controller.setHeightCm(35) }) {
                    Text("35cm", fontSize = 12.sp)
                }
                Button(onClick = { controller.setHeightCm(45) }) {
                    Text("45cm", fontSize = 12.sp)
                }
                Button(onClick = { controller.setHeightCm(55) }) {
                    Text("55cm", fontSize = 12.sp)
                }
            }
        }

        // Avatar Pinch Behavior + Rotation & Vertical Trim
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Button(onClick = { controller.toggleBodyPinchMode() }) {
                Text(
                    text = if (ui.bodyPinchMode == ShowcaseSpatialController.BodyPinchMode.SPIN_360) {
                        "Pinch Avatar: 🔄 Spin 360°"
                    } else {
                        "Pinch Avatar: 🖐 Fine Move"
                    },
                    fontSize = 12.sp,
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { controller.rotateAvatarByDegrees(-35f) }) {
                    Text("⟲ -35°", fontSize = 12.sp)
                }
                Button(onClick = { controller.resetAvatarStageOffsetAndFacing() }) {
                    Text("Reset", fontSize = 12.sp)
                }
                Button(onClick = { controller.rotateAvatarByDegrees(35f) }) {
                    Text("+35° ⟳", fontSize = 12.sp)
                }
            }
        }

        // Floor Height Fine Nudge + Turntable & Pedestal Toggles
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Height Trim:", color = Color(0xFF94A3B8), fontSize = 12.sp)
                Button(onClick = { controller.adjustFloorHeightCm(-3) }) {
                    Text("-3cm", fontSize = 11.sp)
                }
                Button(onClick = { controller.adjustFloorHeightCm(3) }) {
                    Text("+3cm", fontSize = 11.sp)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Spin", color = Color.White, fontSize = 12.sp)
                Switch(
                    checked = ui.turntable,
                    onCheckedChange = { controller.sendRemoteCommand("toggle_turntable") },
                )
                Text("Ring", color = Color.White, fontSize = 12.sp)
                Switch(
                    checked = ui.showPedestal,
                    onCheckedChange = { controller.setShowPedestal(it) },
                )
            }
        }

        // Spacious Bare-Hand Character & Clip Navigation
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Button(onClick = { controller.sendRemoteCommand("prev_char") }) {
                Text("◀ Char", fontSize = 12.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("next_char") }) {
                Text("Char ▶", fontSize = 12.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("prev_clip") }) {
                Text("◀ Clip", fontSize = 12.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("toggle_play") }) {
                Text(if (ui.isPlaying) "❚❚ Pause" else "▶ Play", fontSize = 12.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("next_clip") }) {
                Text("Clip ▶", fontSize = 12.sp)
            }
        }

        Spacer(modifier = Modifier.height(2.dp))

        // PC Connection Bar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Button(onClick = { controller.triggerLanAutoScan() }) {
                Text("Auto-Scan PC", fontSize = 11.sp)
            }
            Button(onClick = { controller.switchEndpointAndReconnect("http://192.168.10.50:3000") }) {
                Text("Wi-Fi .10.50", fontSize = 11.sp)
            }
            Button(onClick = { controller.switchEndpointAndReconnect("http://127.0.0.1:3000") }) {
                Text("USB/ADB", fontSize = 11.sp)
            }
        }
    }
}

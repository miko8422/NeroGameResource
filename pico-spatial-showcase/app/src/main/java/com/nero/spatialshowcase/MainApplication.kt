package com.nero.spatialshowcase

import android.app.Application
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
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
import com.pico.spatial.ui.platform.resize.CaptionBarType
import com.pico.spatial.ui.platform.resize.ContainerResizeType
import com.pico.spatial.ui.platform.resize.VolumeBasePanelType
import kotlinx.coroutines.isActive

/**
 * NeroGameResource Shared-Space Volumetric 3D Avatar Showcase (`MainApplication.kt`)
 * ----------------------------------------------------------------------------------
 * Launches a spacious transparent `1.80m x 1.80m x 1.40m` Gravity-Aligned Volumetric
 * `WindowContainer` in PICO OS 6 **Shared Space** (`enableMaterialBackground = false`).
 *
 *Both the 3D Avatar Model and the Floating XR HUD Panel can be freely pinch-dragged
 * and placed anywhere comfortable alongside your Windows PC Streaming window!
 */
class MainApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        launch {
            WindowContainer(
                id = "NeroAvatarShowcaseVolume",
                form = Form.Volumetric,
                properties = {
                    defaultSize = WindowContainerSize(1.80f, 1.80f, 1.40f, LengthUnit.Meters)
                    resizeType = ContainerResizeType.Automatic
                    enableMaterialBackground = false
                    volumeAlignment = VolumeAlignment.Gravity
                    defaultVolumeBasePanelType = VolumeBasePanelType.Default
                    defaultCaptionBarType = CaptionBarType.AutomaticHide
                },
            ) {
                PicoTheme(colorScheme = defaultColorScheme()) {
                    ShowcaseVolumetricScene()
                }
            }
        }
    }
}

@Composable
fun ShowcaseVolumetricScene() {
    val context = LocalContext.current.applicationContext
    val density = LocalDensity.current
    val controller = remember { ShowcaseSpatialController(context) }
    val ui by controller.uiState.collectAsState()

    LaunchedEffect(controller) {
        controller.runLiveSyncLoop()
    }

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
            .requiredDepth(1400.dp),
    ) {
        SpatialView(
            modifier = Modifier
                .fillMaxSize()
                .requiredDepth(1400.dp)
                .pointerInput(controller) {
                    detectSpatialTapGesture(context, TargetEntity.any()) { tap ->
                        controller.handleSpatialTap(tap.targetEntity)
                    }
                }
                .pointerInput(controller) {
                    detectSpatialDragGesture(
                        context = context,
                        targetedToEntity = TargetEntity.any(),
                        onDragStart = { _, dragVal ->
                            controller.handleDragStart(dragVal.targetEntity)
                        },
                        onDragEnd = {
                            controller.handleDragEnd()
                        },
                        onDragCancel = {
                            controller.handleDragEnd()
                        },
                        onDrag = { dragVal ->
                            val d = dragVal.dragAmount
                            controller.handleDragDelta(
                                dxMeters = d.x * pxToMeters,
                                dyMeters = d.y * pxToMeters,
                                dzMeters = d.z * pxToMeters,
                            )
                        },
                    )
                },
            initial = { content, attachments ->
                content.addEntity(controller.rootEntity)

                attachments.entity("xr_hud")?.let { panel ->
                    panel.components[TransformComponent::class.java]?.setPosition(Vector3.ZERO)
                    controller.hudAnchor.addChild(panel)
                }
            },
            attachments = {
                AttachmentPanel(
                    id = "xr_hud",
                    style = AttachmentPanelStyle(backgroundMaterial = Material.None),
                    alignment = AttachmentPanelComponent.Alignment.CENTER,
                ) {
                    FloatingXrHudCard(
                        ui = ui,
                        controller = controller,
                        pxToMeters = pxToMeters,
                    )
                }
            },
        )
    }
}

@Composable
private fun FloatingXrHudCard(
    ui: ShowcaseSpatialController.UiSnapshot,
    controller: ShowcaseSpatialController,
    pxToMeters: Float,
) {
    if (!ui.showHud) {
        Row(
            modifier = Modifier
                .clip(RoundedCornerShape(18.dp))
                .background(Color(0xB8101622))
                .border(
                    width = 1.dp,
                    color = if (ui.isDraggingPanel) Color(0xFF34D399) else Color(0x88F0C43E),
                    shape = RoundedCornerShape(18.dp),
                )
                .padding(horizontal = 6.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(12.dp))
                    .background(Color(0x6622D3EE))
                    .pointerInput(controller) {
                        detectDragGestures(
                            onDragStart = { controller.handleComposePanelHeaderDragStart() },
                            onDragEnd = { controller.handleComposePanelHeaderDragEnd() },
                            onDragCancel = { controller.handleComposePanelHeaderDragEnd() },
                            onDrag = { change, dragAmount ->
                                change.consume()
                                controller.handleComposePanelHeaderDragDelta(
                                    dxMeters = dragAmount.x * pxToMeters,
                                    dyMeters = -dragAmount.y * pxToMeters,
                                )
                            },
                        )
                    }
                    .padding(horizontal = 8.dp, vertical = 5.dp),
            ) {
                Text("⠿ Drag", fontSize = 10.sp, color = Color(0xFFA5F3FC))
            }
            Button(onClick = { controller.setShowHud(true) }) {
                Text("⚙ XR HUD", fontSize = 11.sp, color = Color(0xFFFDE68A))
            }
        }
        return
    }

    val statusColor = if (ui.connected) Color(0xFF34D399) else Color(0xFFFBBF24)
    val borderColor = if (ui.isDraggingPanel) Color(0xFF34D399) else Color(0x77F0C43E)

    Column(
        modifier = Modifier
            .width(405.dp)
            .clip(RoundedCornerShape(18.dp))
            .background(Color(0xEC0F141E))
            .border(1.5.dp, borderColor, RoundedCornerShape(18.dp))
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        // Dedicated Draggable Grab Strip (works together with the glowing 3D bar right above the panel!)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(if (ui.isDraggingPanel) Color(0x5510B981) else Color(0x4438BDF8))
                .pointerInput(controller) {
                    detectDragGestures(
                        onDragStart = { controller.handleComposePanelHeaderDragStart() },
                        onDragEnd = { controller.handleComposePanelHeaderDragEnd() },
                        onDragCancel = { controller.handleComposePanelHeaderDragEnd() },
                        onDrag = { change, dragAmount ->
                            change.consume()
                            controller.handleComposePanelHeaderDragDelta(
                                dxMeters = dragAmount.x * pxToMeters,
                                dyMeters = -dragAmount.y * pxToMeters,
                            )
                        },
                    )
                }
                .padding(horizontal = 10.dp, vertical = 5.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = if (ui.isDraggingPanel) "🖐 Moving Panel — Release to Lock" else "⠿ Pinch Top Cyan Bar or Drag Here to Move Panel",
                color = Color(0xFFE0F2FE),
                fontSize = 10.sp,
            )
            Text(
                text = if (ui.pcMasterActive) "💻 PC Master" else "Wi-Fi Sync",
                color = Color(0xFF6EE7B7),
                fontSize = 10.sp,
            )
        }

        // Header + Collapse HUD button
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "NERO 3D AVATAR XR · ${ui.gameTitle.uppercase()}",
                    color = Color(0xFFF0C43E),
                    fontSize = 12.sp,
                )
                Text(
                    text = "${if (ui.connected) "● LIVE FROM WINDOWS PC" else "○ CONNECTING"} · ${ui.serverUrl.removePrefix("http://")}",
                    color = statusColor,
                    fontSize = 10.sp,
                )
            }
            Button(onClick = { controller.setShowHud(false) }) {
                Text("Hide", fontSize = 11.sp)
            }
        }

        // Active Character + Motion + Facial Layer summary
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(Color(0x9919202E))
                .padding(horizontal = 10.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Text(
                text = "${ui.charName} (${ui.charId})",
                color = Color.White,
                fontSize = 14.sp,
            )
            Text(
                text = "Motion: ${ui.bodyClip}",
                color = Color(0xFF48C9E8),
                fontSize = 11.sp,
            )
            if (!ui.facialClip.isNullOrBlank()) {
                Text(
                    text = "Face Layer: ${ui.facialClip}",
                    color = Color(0xFFF472B6),
                    fontSize = 10.sp,
                )
            }
            if (ui.loadingAsset) {
                Text(
                    text = ui.statusText,
                    color = Color(0xFFFDE68A),
                    fontSize = 10.sp,
                )
            }
        }

        // Model 3D Drag Mode + Rotation & Layout Placement Controls
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Button(onClick = { controller.toggleAvatarDragMode() }) {
                Text(
                    text = if (ui.avatarDragMode == ShowcaseSpatialController.AvatarDragMode.MOVE_3D) {
                        "Avatar Drag: 🖐 Move 3D"
                    } else {
                        "Avatar Drag: 🔄 Rotate"
                    },
                    fontSize = 10.sp,
                )
            }
            Button(onClick = { controller.rotateAvatarByDegrees(-30f) }) {
                Text("⟲", fontSize = 11.sp)
            }
            Button(onClick = { controller.faceAvatarFront() }) {
                Text("Face Me", fontSize = 10.sp)
            }
            Button(onClick = { controller.rotateAvatarByDegrees(30f) }) {
                Text("⟳", fontSize = 11.sp)
            }
        }

        // Panel Z-Depth Pull/Push & Reset Placement
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                Button(onClick = { controller.nudgePanelDepthMeters(0.08f) }) {
                    Text("Panel Closer", fontSize = 10.sp)
                }
                Button(onClick = { controller.nudgePanelDepthMeters(-0.08f) }) {
                    Text("Panel Further", fontSize = 10.sp)
                }
                Button(onClick = { controller.resetAllLayoutPlacements() }) {
                    Text("Reset Pos", fontSize = 10.sp)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Spin", color = Color.White, fontSize = 10.sp)
                Switch(
                    checked = ui.turntable,
                    onCheckedChange = { controller.sendRemoteCommand("toggle_turntable") },
                )
                Text("Ring", color = Color.White, fontSize = 10.sp)
                Switch(
                    checked = ui.showPedestal,
                    onCheckedChange = { controller.setShowPedestal(it) },
                )
            }
        }

        // Physical 3D Figure Height Presets (35cm Desk .. 165cm Life-Size)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("3D Size: ${ui.heightCm} cm", color = Color.White, fontSize = 11.sp)
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Button(onClick = { controller.setHeightCm(35) }) {
                    Text("35cm", fontSize = 10.sp)
                }
                Button(onClick = { controller.setHeightCm(55) }) {
                    Text("55cm", fontSize = 10.sp)
                }
                Button(onClick = { controller.setHeightCm(100) }) {
                    Text("1.0m", fontSize = 10.sp)
                }
                Button(onClick = { controller.setHeightCm(165) }) {
                    Text("1.65m", fontSize = 10.sp)
                }
            }
        }

        // Quick Playback & Character Controls
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Button(onClick = { controller.sendRemoteCommand("prev_char") }) {
                Text("◀ Char", fontSize = 10.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("next_char") }) {
                Text("Char ▶", fontSize = 10.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("prev_clip") }) {
                Text("◀ Clip", fontSize = 10.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("toggle_play") }) {
                Text(if (ui.isPlaying) "❚❚" else "▶", fontSize = 10.sp)
            }
            Button(onClick = { controller.sendRemoteCommand("next_clip") }) {
                Text("Clip ▶", fontSize = 10.sp)
            }
        }

        Spacer(modifier = Modifier.height(1.dp))

        // Connection helper bar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Button(onClick = { controller.triggerLanAutoScan() }) {
                Text("Auto-Scan PC", fontSize = 10.sp)
            }
            Button(onClick = { controller.switchEndpointAndReconnect("http://192.168.10.50:3000") }) {
                Text("Wi-Fi .10.50", fontSize = 10.sp)
            }
            Button(onClick = { controller.switchEndpointAndReconnect("http://127.0.0.1:3000") }) {
                Text("USB/ADB", fontSize = 10.sp)
            }
        }
    }
}

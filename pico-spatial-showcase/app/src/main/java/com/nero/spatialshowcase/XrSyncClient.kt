package com.nero.spatialshowcase

import android.content.Context
import android.util.Log
import java.io.File
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

/**
 * Zero-Config PC Showcase Discovery & Live Sync HTTP Client (`XrSyncClient.kt`)
 * -----------------------------------------------------------------------------
 * Connects the PICO OS 6 Shared-Space Volumetric Showcase App to the PC's
 * `NeroGameResource/web-showcase` (`server.mjs` on port 3000) over either:
 *   1. `http://127.0.0.1:3000` (`adb reverse tcp:3000 tcp:3000` tunnel)
 *   2. `http://192.168.10.50:3000` (or saved LAN IP)
 *   3. Automatic parallel `/24` Wi-Fi subnet discovery (`autoDiscoverLanServer()`)
 */
class XrSyncClient(context: Context) {

    data class XrRemoteState(
        val serverBootId: String,
        val assetSignature: String,
        val assetRevision: Int,
        val playbackRevision: Int,
        val triggerNonce: Int,
        val game: String,
        val gameTitle: String,
        val charId: String,
        val charName: String,
        val bodyClip: String?,
        val facialClip: String?,
        val shaderMode: String,
        val lockRootXZ: Boolean,
        val isPlaying: Boolean,
        val loop: Boolean,
        val speed: Float,
        val currentTime: Float,
        val scrubNonce: Int,
        val duration: Float,
        val turntable: Boolean,
        val xrHeightCm: Int,
        val unscaledHeightMeters: Float,
        val pcMasterConnected: Boolean,
    )

    data class MorphChannelTrack(
        val index: Int,
        val name: String,
        val weights: FloatArray,
    )

    data class MorphMeshTrack(
        val nodeName: String,
        val meshName: String,
        val numTargets: Int,
        val channels: List<MorphChannelTrack>,
    )

    data class MorphTimeline(
        val duration: Float,
        val fps: Float,
        val frameCount: Int,
        val meshes: List<MorphMeshTrack>,
    )

    companion object {
        private const val TAG = "XrSyncClient"
        private const val PREFS_NAME = "nero_spatial_showcase_prefs"
        private const val KEY_BASE_URL = "pc_showcase_base_url"
        private const val DEFAULT_LAN_URL = "http://192.168.10.50:3000"
        private const val LOCALHOST_URL = "http://127.0.0.1:3000"
        private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
    }

    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val fastProbeClient = OkHttpClient.Builder()
        .connectTimeout(550, TimeUnit.MILLISECONDS)
        .readTimeout(900, TimeUnit.MILLISECONDS)
        .build()

    private val pollClient = OkHttpClient.Builder()
        .connectTimeout(1500, TimeUnit.MILLISECONDS)
        .readTimeout(3500, TimeUnit.MILLISECONDS)
        .retryOnConnectionFailure(true)
        .build()

    private val downloadClient = OkHttpClient.Builder()
        .connectTimeout(3500, TimeUnit.MILLISECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .build()

    @Volatile
    var activeBaseUrl: String = prefs.getString(KEY_BASE_URL, DEFAULT_LAN_URL) ?: DEFAULT_LAN_URL
        private set

    fun setBaseUrl(url: String) {
        val clean = url.trim().trimEnd('/')
        val normalized = if (clean.startsWith("http://") || clean.startsWith("https://")) {
            clean
        } else {
            "http://$clean"
        }
        val withPort = if (normalized.substringAfter("://").contains(":")) {
            normalized
        } else {
            "$normalized:3000"
        }
        activeBaseUrl = withPort
        prefs.edit().putString(KEY_BASE_URL, withPort).apply()
    }

    /**
     * Probes `127.0.0.1:3000` (`adb reverse`), saved URL, `192.168.10.50:3000`, and if needed
     * scans the headset's active `/24` Wi-Fi subnet on port 3000 in `< 1.2s`.
     */
    suspend fun autoConnectOrDiscover(): String? = withContext(Dispatchers.IO) {
        val candidates = linkedSetOf(
            DEFAULT_LAN_URL,
            activeBaseUrl,
            LOCALHOST_URL,
        )
        for (url in candidates) {
            if (probeServerUrl(url)) {
                setBaseUrl(url)
                Log.i(TAG, "Connected directly to PC showcase at $url")
                return@withContext url
            }
        }
        autoDiscoverLanServer()
    }

    suspend fun autoDiscoverLanServer(): String? = withContext(Dispatchers.IO) {
        // First re-check localhost (`adb reverse`) and default PC IP
        for (quick in listOf(LOCALHOST_URL, DEFAULT_LAN_URL)) {
            if (probeServerUrl(quick)) {
                setBaseUrl(quick)
                return@withContext quick
            }
        }

        val prefixes = collectDeviceIpv4Prefixes()
        if (prefixes.isEmpty()) return@withContext null

        val gate = Semaphore(32)
        for (prefix in prefixes) {
            val found = coroutineScope {
                (1..254).map { host ->
                    async {
                        gate.withPermit {
                            val candidate = "http://$prefix.$host:3000"
                            if (probeServerUrl(candidate)) candidate else null
                        }
                    }
                }.awaitAll().firstOrNull { it != null }
            }
            if (found != null) {
                setBaseUrl(found)
                Log.i(TAG, "Auto-discovered PC NeroGameResource showcase at $found")
                return@withContext found
            }
        }
        null
    }

    private fun collectDeviceIpv4Prefixes(): List<String> {
        val prefixes = LinkedHashSet<String>()
        runCatching {
            val ifaces = NetworkInterface.getNetworkInterfaces() ?: return emptyList()
            while (ifaces.hasMoreElements()) {
                val nif = ifaces.nextElement()
                if (!nif.isUp || nif.isLoopback) continue
                val addrs = nif.inetAddresses
                while (addrs.hasMoreElements()) {
                    val addr = addrs.nextElement()
                    if (addr is Inet4Address && !addr.isLoopbackAddress) {
                        val ip = addr.hostAddress ?: continue
                        if (!ip.startsWith("169.254.")) {
                            val dot = ip.lastIndexOf('.')
                            if (dot > 0) prefixes.add(ip.substring(0, dot))
                        }
                    }
                }
            }
        }
        prefixes.add("192.168.10")
        return prefixes.toList()
    }

    private fun probeServerUrl(baseUrl: String): Boolean {
        return runCatching {
            val req = Request.Builder()
                .url("$baseUrl/api/xr/state?client=pico&device=PICO_OS6_SharedSpace")
                .get()
                .build()
            fastProbeClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return false
                val body = resp.body?.string() ?: return false
                val json = JSONObject(body)
                json.optBoolean("ok", false) && json.has("assetRevision")
            }
        }.getOrDefault(false)
    }

    suspend fun fetchState(): Result<XrRemoteState> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("$activeBaseUrl/api/xr/state?client=pico&device=PICO_OS6_SharedSpace")
                .get()
                .build()
            pollClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    throw IllegalStateException("HTTP ${resp.code}")
                }
                val body = resp.body?.string() ?: throw IllegalStateException("Empty state body")
                parseRemoteState(JSONObject(body))
            }
        }
    }

    suspend fun sendCommand(action: String, heightCm: Int? = null): Result<XrRemoteState> =
        withContext(Dispatchers.IO) {
            runCatching {
                val payload = JSONObject().put("action", action)
                if (heightCm != null) payload.put("heightCm", heightCm)
                val req = Request.Builder()
                    .url("$activeBaseUrl/api/xr/command")
                    .post(payload.toString().toRequestBody(JSON_MEDIA))
                    .build()
                pollClient.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                    val body = resp.body?.string() ?: throw IllegalStateException("Empty command response")
                    parseRemoteState(JSONObject(body))
                }
            }
        }

    private fun buildAssetQueryString(remote: XrRemoteState): String {
        fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")
        return buildString {
            append("rev=").append(remote.assetRevision)
            append("&sig=").append(enc(remote.assetSignature))
            append("&game=").append(enc(remote.game))
            append("&charId=").append(enc(remote.charId))
            append("&bodyClip=").append(enc(remote.bodyClip ?: ""))
            append("&facialClip=").append(enc(remote.facialClip ?: ""))
            append("&shaderMode=").append(enc(remote.shaderMode))
            append("&lockRootXZ=1")
        }
    }

    suspend fun downloadSyncedAvatarGlb(remote: XrRemoteState, outFile: File): Result<File> =
        withContext(Dispatchers.IO) {
            runCatching {
                val tmpFile = File(outFile.parentFile, "${outFile.name}.part")
                val qs = buildAssetQueryString(remote)
                val req = Request.Builder()
                    .url("$activeBaseUrl/api/xr/synced-avatar.glb?$qs")
                    .get()
                    .build()
                downloadClient.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        throw IllegalStateException("GLB HTTP ${resp.code}")
                    }
                    val stream = resp.body?.byteStream() ?: throw IllegalStateException("Empty GLB stream")
                    stream.use { input ->
                        tmpFile.outputStream().use { output ->
                            input.copyTo(output, bufferSize = 64 * 1024)
                        }
                    }
                }
                if (outFile.exists()) outFile.delete()
                if (!tmpFile.renameTo(outFile)) {
                    tmpFile.copyTo(outFile, overwrite = true)
                    tmpFile.delete()
                }
                outFile
            }
        }

    suspend fun fetchMorphTimeline(remote: XrRemoteState): Result<MorphTimeline> =
        withContext(Dispatchers.IO) {
            runCatching {
                val qs = buildAssetQueryString(remote)
                val req = Request.Builder()
                    .url("$activeBaseUrl/api/xr/morph-timeline?$qs")
                    .get()
                    .build()
                downloadClient.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) throw IllegalStateException("Morph HTTP ${resp.code}")
                    val body = resp.body?.string() ?: throw IllegalStateException("Empty morph JSON")
                    val root = JSONObject(body)
                    val dur = root.optDouble("duration", 1.0).toFloat().coerceAtLeast(0.001f)
                    val fps = root.optDouble("fps", 30.0).toFloat().coerceAtLeast(1f)
                    val frameCount = root.optInt("frameCount", 2).coerceAtLeast(1)
                    val meshesArr = root.optJSONArray("meshes")
                    val meshTracks = ArrayList<MorphMeshTrack>()
                    if (meshesArr != null) {
                        for (i in 0 until meshesArr.length()) {
                            val mo = meshesArr.getJSONObject(i)
                            val chArr = mo.optJSONArray("channels")
                            val chList = ArrayList<MorphChannelTrack>()
                            if (chArr != null) {
                                for (c in 0 until chArr.length()) {
                                    val co = chArr.getJSONObject(c)
                                    val wArr = co.optJSONArray("weights")
                                    val weights = FloatArray(wArr?.length() ?: 0)
                                    if (wArr != null) {
                                        for (k in 0 until wArr.length()) {
                                            weights[k] = wArr.optDouble(k, 0.0).toFloat()
                                        }
                                    }
                                    chList.add(
                                        MorphChannelTrack(
                                            index = co.optInt("index", 0),
                                            name = co.optString("name", ""),
                                            weights = weights,
                                        )
                                    )
                                }
                            }
                            meshTracks.add(
                                MorphMeshTrack(
                                    nodeName = mo.optString("nodeName", ""),
                                    meshName = mo.optString("meshName", ""),
                                    numTargets = mo.optInt("numTargets", 0),
                                    channels = chList,
                                )
                            )
                        }
                    }
                    MorphTimeline(
                        duration = dur,
                        fps = fps,
                        frameCount = frameCount,
                        meshes = meshTracks,
                    )
                }
            }
        }

    private fun parseRemoteState(j: JSONObject): XrRemoteState {
        val bodyRaw = if (j.isNull("bodyClip")) null else j.optString("bodyClip", "").ifBlank { null }
        val faceRaw = if (j.isNull("facialClip")) null else j.optString("facialClip", "").ifBlank { null }
        val rev = j.optInt("assetRevision", 1)
        val bootId = j.optString("serverBootId", "legacy")
        val game = j.optString("game", "endfield")
        val charId = j.optString("charId", "chr_0004_pelica")
        val shader = j.optString("shaderMode", "cel")
        val sig = j.optString("assetSignature", "").ifBlank {
            "$bootId|$rev|$game|$charId|${bodyRaw ?: ""}|${faceRaw ?: ""}|$shader"
        }
        return XrRemoteState(
            serverBootId = bootId,
            assetSignature = sig,
            assetRevision = rev,
            playbackRevision = j.optInt("playbackRevision", 1),
            triggerNonce = j.optInt("triggerNonce", rev),
            game = game,
            gameTitle = j.optString("gameTitle", "Arknights: Endfield"),
            charId = charId,
            charName = j.optString("charName", "Perlica"),
            bodyClip = bodyRaw,
            facialClip = faceRaw,
            shaderMode = shader,
            lockRootXZ = j.optBoolean("lockRootXZ", true),
            isPlaying = j.optBoolean("isPlaying", true),
            loop = j.optBoolean("loop", true),
            speed = j.optDouble("speed", 1.0).toFloat().coerceIn(0.1f, 4.0f),
            currentTime = j.optDouble("currentTime", 0.0).toFloat().coerceAtLeast(0f),
            scrubNonce = j.optInt("scrubNonce", 0),
            duration = j.optDouble("duration", 1.0).toFloat().coerceAtLeast(0.001f),
            turntable = j.optBoolean("turntable", false),
            xrHeightCm = j.optInt("xrHeightCm", 35).coerceIn(15, 200),
            unscaledHeightMeters = j.optDouble("unscaledHeightMeters", 1.66).toFloat().coerceIn(0.5f, 3.0f),
            pcMasterConnected = j.optBoolean("pcMasterConnected", false),
        )
    }
}

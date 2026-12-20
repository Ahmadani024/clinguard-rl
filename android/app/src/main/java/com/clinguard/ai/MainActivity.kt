package com.clinguard.ai

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.WindowInsetsControllerCompat
import androidx.webkit.WebViewAssetLoader
import java.io.File

class MainActivity : AppCompatActivity() {

    companion object {
        private const val TRUSTED_ORIGIN = "https://appassets.androidplatform.net/"
        private const val ENTRY_URL = "https://appassets.androidplatform.net/assets/index.html"
    }

    private lateinit var webView: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var cameraPhotoUri: Uri? = null
    private var cameraPhotoFile: File? = null

    private val cameraPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    private val fileChooserLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val callback = filePathCallback ?: return@registerForActivityResult
            filePathCallback = null

            if (result.resultCode == Activity.RESULT_OK) {
                val dataUri = result.data?.data
                val uris = when {
                    dataUri != null -> {
                        // User picked gallery image; delete unused temporary camera file immediately
                        deleteTempCameraFile()
                        arrayOf(dataUri)
                    }
                    cameraPhotoUri != null -> arrayOf(cameraPhotoUri!!)
                    else -> {
                        deleteTempCameraFile()
                        null
                    }
                }
                callback.onReceiveValue(uris)
            } else {
                // Cancelled: delete unused temporary camera file immediately
                deleteTempCameraFile()
                callback.onReceiveValue(null)
            }
            cameraPhotoUri = null
        }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Clean up any leftover temporary scan files from prior sessions
        purgeAllTempScans()

        WindowInsetsControllerCompat(window, window.decorView).isAppearanceLightStatusBars = true

        webView = WebView(this)
        setContentView(webView)

        val settings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        // Local assets are served securely via WebViewAssetLoader; disable direct file/content URL access
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.mediaPlaybackRequiresUserGesture = false

        val assetLoader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()

        webView.addJavascriptInterface(ClinGuardBridge(this, webView) { purgeAllTempScans() }, "ClinGuardNative")

        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(
                view: WebView,
                request: WebResourceRequest
            ): WebResourceResponse? {
                return assetLoader.shouldInterceptRequest(request.url)
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return true
                val url = uri.toString()
                if (url.startsWith(TRUSTED_ORIGIN)) {
                    return false
                }
                if (uri.scheme == "https" || uri.scheme == "http") {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                }
                return true
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                deleteTempCameraFile()

                val galleryIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "image/*"
                }

                val extraIntents = mutableListOf<Intent>()
                if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA)
                    == PackageManager.PERMISSION_GRANTED
                ) {
                    val photoFile = File.createTempFile("rx_scan_", ".jpg", cacheDir)
                    cameraPhotoFile = photoFile
                    val uri = FileProvider.getUriForFile(
                        this@MainActivity,
                        "${packageName}.fileprovider",
                        photoFile
                    )
                    cameraPhotoUri = uri
                    val camIntent = Intent(MediaStore.ACTION_IMAGE_CAPTURE).apply {
                        putExtra(MediaStore.EXTRA_OUTPUT, uri)
                        addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                    }
                    extraIntents.add(camIntent)
                } else {
                    cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
                }

                val chooser = Intent.createChooser(galleryIntent, "Scan Order or Choose Image").apply {
                    if (extraIntents.isNotEmpty()) {
                        putExtra(Intent.EXTRA_INITIAL_INTENTS, extraIntents.toTypedArray())
                    }
                }
                fileChooserLauncher.launch(chooser)
                return true
            }
        }

        webView.loadUrl(ENTRY_URL)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })
    }

    override fun onDestroy() {
        purgeAllTempScans()
        super.onDestroy()
    }

    private fun deleteTempCameraFile() {
        cameraPhotoFile?.let { f ->
            if (f.exists()) f.delete()
        }
        cameraPhotoFile = null
    }

    private fun purgeAllTempScans() {
        cacheDir.listFiles { f -> f.name.startsWith("rx_scan_") && f.name.endsWith(".jpg") }
            ?.forEach { it.delete() }
        cameraPhotoFile = null
    }

    class ClinGuardBridge(
        private val ctx: Context,
        private val webView: WebView,
        private val onClearScans: () -> Unit
    ) {
        private fun runIfTrusted(action: () -> Unit) {
            webView.post {
                val current = webView.url ?: return@post
                if (current.startsWith(TRUSTED_ORIGIN)) {
                    action()
                }
            }
        }

        private fun getVibrator(): Vibrator? {
            return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val vm = ctx.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager
                vm?.defaultVibrator
            } else {
                @Suppress("DEPRECATION")
                ctx.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            }
        }

        @JavascriptInterface
        fun vibrateDanger() = runIfTrusted {
            val v = getVibrator() ?: return@runIfTrusted
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                v.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 80, 60, 120), -1))
            } else {
                @Suppress("DEPRECATION")
                v.vibrate(150)
            }
        }

        @JavascriptInterface
        fun vibrateSafe() = runIfTrusted {
            val v = getVibrator() ?: return@runIfTrusted
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                v.vibrate(VibrationEffect.createOneShot(30, VibrationEffect.DEFAULT_AMPLITUDE))
            } else {
                @Suppress("DEPRECATION")
                v.vibrate(30)
            }
        }

        @JavascriptInterface
        fun showToast(message: String) = runIfTrusted {
            Toast.makeText(ctx, message.take(120), Toast.LENGTH_SHORT).show()
        }

        @JavascriptInterface
        fun clearTempScans() = runIfTrusted {
            onClearScans()
        }
    }
}

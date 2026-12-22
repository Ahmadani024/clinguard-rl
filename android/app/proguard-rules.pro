# Keep ClinGuard WebView JS bridge
-keepclassmembers class com.clinguard.ai.MainActivity$ClinGuardBridge { *; }
# The page calls these by name, so R8 must not rename or drop them
-keepclassmembers class * { @android.webkit.JavascriptInterface <methods>; }

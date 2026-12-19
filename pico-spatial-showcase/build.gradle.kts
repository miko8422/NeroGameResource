plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.compose.compiler) apply false
}

subprojects {
    configurations.all {
        resolutionStrategy {
            exclude("androidx.compose.ui", "ui")
            exclude("androidx.compose.ui", "ui-graphics")
            exclude("androidx.compose.ui", "ui-text")
            exclude("androidx.compose.foundation", "foundation")
        }
    }
}

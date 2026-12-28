plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val ownKey: String? = System.getenv("KEYSTORE_FILE")

android {
    namespace = "weip.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.wewe00220033.weip"
        minSdk = 26
        targetSdk = 35
        versionCode = 20
        versionName = "0.13.1"
        // An update signed with any other key is refused.
        buildConfigField("String", "SIGNER", "\"${rootProject.file(".github/signer.sha256").readText().trim()}\"")
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    signingConfigs {
        create("own") {
            storeFile = ownKey?.let { file(it) }
            storePassword = System.getenv("KEYSTORE_PASSWORD")
            keyAlias = "release"
            keyPassword = System.getenv("KEYSTORE_PASSWORD")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false // the tests run on exactly what is published
            // Without a key of our own the APK gets a temporary one, and cannot update an older copy.
            signingConfig = signingConfigs.getByName(if (ownKey != null) "own" else "debug")
        }
    }
    testBuildType = "release"

    buildFeatures { buildConfig = true }
    packaging { resources.excludes += listOf("META-INF/*.version", "kotlin/**", "DebugProbesKt.bin") }

    sourceSets.getByName("androidTest") {
        java.srcDir("../core/src/fake/kotlin")
        resources.srcDir("../core/build/test-certificate")
    }
}

kotlin {
    jvmToolchain(17)
}

tasks.configureEach {
    if ("AndroidTest" in name) dependsOn(":core:makeTestCertificate")
}

dependencies {
    implementation(project(":core"))
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}

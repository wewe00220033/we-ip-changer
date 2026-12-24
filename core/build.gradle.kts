// Everything that is not Android: the router, the checks and the steps of a change.
plugins {
    id("org.jetbrains.kotlin.jvm")
}

kotlin {
    jvmToolchain(17)
    // The pretend router is also used by the app's own tests.
    sourceSets.getByName("test") { kotlin.srcDir("src/fake/kotlin") }
}

/** A throwaway certificate for the pretend router, so that no key is stored in the project. */
val makeTestCertificate by tasks.registering(Exec::class) {
    val folder = layout.buildDirectory.dir("test-certificate").get().asFile
    val file = folder.resolve("fake-router.p12")
    outputs.file(file)
    doFirst {
        folder.mkdirs()
        file.delete()
    }
    commandLine(
        "keytool", "-J-Dkeystore.pkcs12.legacy", "-genkeypair", "-alias", "fake", "-keyalg", "RSA",
        "-keysize", "2048", "-validity", "30", "-dname", "CN=fake-router", "-storetype", "PKCS12",
        "-storepass", "test-only", "-keystore", file.path,
    )
}

sourceSets.test {
    resources.srcDir(makeTestCertificate.map { it.outputs.files.singleFile.parentFile })
}

dependencies {
    compileOnly("org.json:json:20240303") // part of Android itself
    testImplementation("org.json:json:20240303")
    testImplementation("junit:junit:4.13.2")
}

tasks.test {
    testLogging { exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL }
}

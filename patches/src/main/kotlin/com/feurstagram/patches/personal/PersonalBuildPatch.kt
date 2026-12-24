package com.feurstagram.patches.personal

import app.morphe.patcher.patch.ApkFileType
import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.bytecodePatch
import app.morphe.patcher.patch.resourcePatch
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction
import com.android.tools.smali.dexlib2.iface.reference.MethodReference
import com.feurstagram.patches.shared.Constants.COMPATIBILITY_INSTAGRAM
import com.feurstagram.patches.shared.Constants.EXTENSION
import org.w3c.dom.Document
import org.w3c.dom.Element

private const val REPOSITORY = "jademinrabbit09/FeurStagram---freind-s-reel-is-available"
private const val PATCH_VERSION = "2.0.0"
private const val FEATURES = "dm-single-reel,dm-return,reels-tab-block,explore-block,stories-notes-account-access,upstream-ad-block"
private const val PERSONAL_UPDATER = "Lcom/feurstagram/extension/personal/PersonalUpdateChecker;"
private const val OFFICIAL_UPDATER = "Lcom/feurstagram/extension/UpdateChecker;"
internal val CLONE_COMPATIBILITY = Compatibility(
    name = "Feurstagram Personal Clone",
    packageName = "com.instagram.android.feurstagram",
    apkFileType = ApkFileType.APK,
    appIconColor = 0xFC483C,
    targets = listOf(AppTarget(version = null)),
)

/** Include and validate the compiled runtime; a report with this name is mandatory. */
@Suppress("unused")
val personalUpdateSafetyPatch = bytecodePatch(
    name = "Personal update safety",
    description = "Uses only validated personal releases and preserves safe feature defaults.",
    default = true,
) {
    compatibleWith(COMPATIBILITY_INSTAGRAM, CLONE_COMPATIBILITY)
    extendWith(EXTENSION)
    execute {
        classDefBy("Lcom/feurstagram/extension/personal/UpdatePolicy;")
        classDefBy(PERSONAL_UPDATER)
        val settings = classDefBy("Lcom/feurstagram/extension/Settings;")
        val calls = settings.methods.flatMap { method ->
            method.implementation?.instructions?.mapNotNull {
                ((it as? ReferenceInstruction)?.reference as? MethodReference)?.definingClass
            } ?: emptyList()
        }
        check(OFFICIAL_UPDATER !in calls) { "Official updater remains active in Settings" }
        check(PERSONAL_UPDATER in calls) { "Personal updater is not wired into Settings" }
    }
}

/** Build identity is mandatory and cannot silently fall back to an upstream APK. */
@Suppress("unused")
val personalBuildIdentityPatch = resourcePatch(
    name = "Personal build identity",
    description = "Stamps source, upstream, custom version and increasing update identity into the APK.",
    default = true,
) {
    compatibleWith(COMPATIBILITY_INSTAGRAM, CLONE_COMPATIBILITY)
    execute {
        val versionCode = requiredBuildValue("FEUR_PERSONAL_VERSION_CODE").toInt()
        val sourceCommit = requiredBuildValue("FEUR_PERSONAL_SOURCE_COMMIT")
        val upstreamCommit = requiredBuildValue("FEUR_PERSONAL_UPSTREAM_COMMIT")
        val upstreamTag = requiredBuildValue("FEUR_PERSONAL_UPSTREAM_TAG")
        document("AndroidManifest.xml").use { document ->
            stampPersonalBuildIdentity(document, versionCode, sourceCommit, upstreamTag, upstreamCommit)
        }
    }
}

/** Apply the resource patch's real transformation only after all input checks pass. */
fun stampPersonalBuildIdentity(
    document: Document,
    versionCode: Int,
    sourceCommit: String,
    upstreamTag: String,
    upstreamCommit: String,
) {
    require(versionCode in 385611396..2100000000) { "Personal versionCode is outside the update range" }
    require(sourceCommit.matches(Regex("[0-9a-f]{40}")) && upstreamCommit.matches(Regex("[0-9a-f]{40}"))) {
        "Personal source/upstream commits must be pinned SHA values"
    }
    require(upstreamTag.matches(Regex("v[0-9]+(?:-[0-9]+){4}(?:-[0-9]+)?"))) { "Invalid upstream tag" }
    val manifest = document.documentElement
    val baseVersion = manifest.getAttribute("android:versionName")
    require(baseVersion.matches(Regex("[0-9]+(?:\\.[0-9]+){4}"))) {
        "Input versionName is not an unmodified Instagram base version: $baseVersion"
    }
    require(versionCode > manifest.getAttribute("android:versionCode").toLong()) {
        "Personal versionCode must exceed the input versionCode"
    }
    val applications = manifest.getElementsByTagName("application")
    require(applications.length == 1) { "Ambiguous application manifest" }
    val application = applications.item(0) as Element
    val personal = "com.feurstagram.extension.personal."
    for (kind in listOf("activity", "service")) {
        val nodes = application.getElementsByTagName(kind)
        require((0 until nodes.length).none {
            (nodes.item(it) as Element).getAttribute("android:name").startsWith(personal)
        }) { "Duplicate personal notification component" }
    }
    val existing = application.getElementsByTagName("meta-data")
    for (index in existing.length - 1 downTo 0) {
        val item = existing.item(index) as Element
        require(!item.getAttribute("android:name").startsWith("feur.personal.")) {
            "Input APK already contains personal metadata; use a trusted original base"
        }
    }
    val markers = mapOf(
        "feur.personal.repository" to REPOSITORY,
        "feur.personal.patchVersion" to PATCH_VERSION,
        "feur.personal.sourceCommit" to sourceCommit,
        "feur.personal.upstreamTag" to upstreamTag,
        "feur.personal.upstreamCommit" to upstreamCommit,
        "feur.personal.features" to FEATURES,
    )
    manifest.setAttribute("android:versionCode", versionCode.toString())
    manifest.setAttribute("android:versionName", "$baseVersion-personal.$PATCH_VERSION")
    application.appendChild(document.createElement("service").apply {
        setAttribute("android:name", personal + "UpdateJob")
        setAttribute("android:permission", "android.permission.BIND_JOB_SERVICE")
        setAttribute("android:exported", "true")
    })
    application.appendChild(document.createElement("activity").apply {
        setAttribute("android:name", personal + "UpdateActivity")
        setAttribute("android:exported", "false")
        setAttribute("android:excludeFromRecents", "true")
        setAttribute("android:theme", "@android:style/Theme.Material.Light.NoActionBar")
    })
    markers.forEach { (name, value) ->
        application.appendChild(document.createElement("meta-data").apply {
            setAttribute("android:name", name)
            setAttribute("android:value", value)
        })
    }
}

private fun requiredBuildValue(name: String): String =
    requireNotNull(System.getenv(name)?.takeIf { it.isNotBlank() }) {
        "Missing $name; use scripts/personal/build_candidate.py for a reviewable signed build"
    }

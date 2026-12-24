/*
 * Reels input guards adapted from Piko:
 * https://github.com/crimera/piko
 * See NOTICE for the retained Piko GPLv3 attribution requirement.
 */
package com.feurstagram.patches.reels

import app.morphe.patcher.Fingerprint
import app.morphe.patcher.extensions.InstructionExtensions.addInstructions
import app.morphe.patcher.patch.ApkFileType
import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.bytecodePatch
import app.morphe.patcher.util.proxy.mutableTypes.MutableMethod
import com.android.tools.smali.dexlib2.AccessFlags
import com.android.tools.smali.dexlib2.iface.reference.FieldReference
import com.feurstagram.patches.shared.Constants.COMPATIBILITY_INSTAGRAM
import com.feurstagram.patches.shared.Constants.EXTENSION

private const val PAGER_TYPE = "Landroidx/viewpager2/widget/ViewPager2;"
private const val CONFIG = "Lcom/feurstagram/extension/Config;"

// Also accept the official clone so this guard can be added without rewriting resources.
private val FEURSTAGRAM_CLONE = Compatibility(
    name = "Feurstagram",
    packageName = "com.instagram.android.feurstagram",
    apkFileType = ApkFileType.APK,
    appIconColor = 0xFC483C,
    targets = listOf(AppTarget(version = null)),
)

private object ClipsViewAtIndexFingerprint : Fingerprint(
    strings = listOf("ClipsViewPagerImpl_getViewAtIndex"),
    parameters = listOf("I"),
    returnType = "Landroid/view/View;",
    custom = { method, classDef ->
        !AccessFlags.STATIC.isSet(method.accessFlags) &&
            classDef.fields.any {
                it.type == PAGER_TYPE && !AccessFlags.STATIC.isSet(it.accessFlags)
            }
    },
)

private object ClipsRefreshInterceptFingerprint : Fingerprint(
    definingClass = "Linstagram/features/clips/viewer/ui/ClipsSwipeRefreshLayout;",
    name = "onInterceptTouchEvent",
    parameters = listOf("Landroid/view/MotionEvent;"),
    returnType = "Z",
)

@Suppress("unused")
val disableReelsScrollingPatch = bytecodePatch(
    name = "Disable Reels scrolling",
    description = "Prevents swiping to another Reel and pulling to refresh when Reels are blocked, " +
        "while keeping the opened video playable.",
    default = true,
) {
    compatibleWith(COMPATIBILITY_INSTAGRAM, FEURSTAGRAM_CLONE)
    extendWith(EXTENSION)

    execute {
        // Resolve both exact targets before changing either method.
        val pagerMethod = ClipsViewAtIndexFingerprint.method
        val refreshMethod = ClipsRefreshInterceptFingerprint.method
        val pagerField = ClipsViewAtIndexFingerprint.classDef.fields.single {
            it.type == PAGER_TYPE && !AccessFlags.STATIC.isSet(it.accessFlags)
        }
        pagerMethod.requireScratchRegisters(2)
        refreshMethod.requireScratchRegisters(1)
        pagerMethod.blockReelsUserInput(pagerField)
        refreshMethod.blockReelsRefresh()
    }
}

private fun MutableMethod.requireScratchRegisters(count: Int) {
    require(!AccessFlags.STATIC.isSet(accessFlags)) { "Reels input hook must be an instance method: $this" }
    val parameterRegisters = 1 + parameterTypes.sumOf {
        if (it.toString() == "J" || it.toString() == "D") 2 else 1
    }
    val locals = requireNotNull(implementation) { "Reels input hook has no body: $this" }
        .registerCount - parameterRegisters
    require(locals >= count) { "Reels input hook needs $count scratch registers, found $locals: $this" }
}

internal fun MutableMethod.blockReelsUserInput(pagerField: FieldReference) {
    requireScratchRegisters(2)
    require(pagerField.type == PAGER_TYPE && pagerField.definingClass == definingClass) {
        "Reels pager field does not belong to the matched viewer: $pagerField"
    }
    addInstructions(
        0,
        """
            invoke-static {}, $CONFIG->isReelsBlocked()Z
            move-result v0
            if-eqz v0, :feur_original
            move-object/from16 v0, p0
            iget-object v0, v0, $pagerField
            if-eqz v0, :feur_original
            const/4 v1, 0x0
            invoke-virtual { v0, v1 }, $PAGER_TYPE->setUserInputEnabled(Z)V
            :feur_original
            nop
        """,
    )
}

internal fun MutableMethod.blockReelsRefresh() {
    requireScratchRegisters(1)
    addInstructions(
        0,
        """
            invoke-static {}, $CONFIG->isReelsBlocked()Z
            move-result v0
            if-eqz v0, :feur_original
            const/4 v0, 0x0
            return v0
            :feur_original
            nop
        """,
    )
}

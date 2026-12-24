package com.feurstagram.patches.personal

import app.morphe.patcher.Fingerprint
import app.morphe.patcher.extensions.InstructionExtensions.addInstructions
import app.morphe.patcher.patch.bytecodePatch
import app.morphe.patcher.util.proxy.mutableTypes.MutableMethod
import com.android.tools.smali.dexlib2.AccessFlags
import com.android.tools.smali.dexlib2.Opcode
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction
import com.android.tools.smali.dexlib2.iface.instruction.WideLiteralInstruction
import com.android.tools.smali.dexlib2.iface.reference.FieldReference
import com.feurstagram.patches.shared.Constants.COMPATIBILITY_INSTAGRAM
import com.feurstagram.patches.shared.Constants.EXTENSION

private const val CONFIG = "Lcom/feurstagram/extension/Config;"
private const val SESSION = "Lcom/instagram/common/session/UserSession;"

// The same contacts dialog is opened by deliberate clicks. Only stop the scheduled
// caller used on resume, before it records an impression or updates the cooldown.
private object ContactsDialog : Fingerprint(
    parameters = listOf("Ljava/lang/Integer;", "Z", "Z", "Z"),
    returnType = "V",
    strings = listOf("ci_modal_impression"),
)

private object LocationPrimer : Fingerprint(
    definingClass = "Lcom/instagram/location/impl/LocationPluginImpl;",
    name = "shouldUseDevicePermissionKit",
    returnType = "Z",
    custom = { method, _ -> method.parameterTypes.size == 2 && method.parameterTypes.first().toString() == SESSION },
)

private object OpenScreen : Fingerprint(
    returnType = "V",
    strings = listOf("BloksScreenQuery.parallelFetch", "BloksScreenQuery.openScreen"),
    custom = { method, _ -> method.parameterTypes.size == 5 &&
        method.parameterTypes.first().toString() == "Landroid/content/Context;" &&
        method.parameterTypes.last().toString() == "Z" && !AccessFlags.STATIC.isSet(method.accessFlags) },
)

private fun MutableMethod.checkLocals(count: Int) {
    val receiver = if (AccessFlags.STATIC.isSet(accessFlags)) 0 else 1
    val parameters = parameterTypes.sumOf { if (it.toString() in listOf("J", "D")) 2 else 1 }
    require(requireNotNull(implementation).registerCount >= receiver + parameters + count) {
        "No free registers for permission reminder guard: $this"
    }
}

@Suppress("unused")
val permissionRemindersPatch = bytecodePatch(
    name = "Hide permission reminders",
    description = "Skip automatic contacts and location reminders without changing Android permissions.",
    default = true,
) {
    compatibleWith(COMPATIBILITY_INSTAGRAM, CLONE_COMPATIBILITY)
    extendWith(EXTENSION)
    execute {
        val dialog = ContactsDialog.method.toString()
        val automatic = Fingerprint(
            returnType = "V",
            custom = { method, _ ->
                val args = method.parameterTypes
                args.size == 4 && args[0].toString() == "Landroid/content/Context;" &&
                    args[1].toString() == "Landroidx/fragment/app/Fragment;" && args[3].toString() == SESSION &&
                    method.implementation?.instructions?.any { (it as? WideLiteralInstruction)?.wideLiteral == 86400000L } == true &&
                    method.implementation?.instructions?.any { (it as? ReferenceInstruction)?.reference?.toString() == dialog } == true
            },
        ).method
        val location = LocationPrimer.method
        val screen = OpenScreen.method
        automatic.checkLocals(1)
        location.checkLocals(1)
        screen.checkLocals(2)
        val ids = requireNotNull(screen.implementation).instructions.mapNotNull {
            if (it.opcode != Opcode.IGET_OBJECT) return@mapNotNull null
            ((it as ReferenceInstruction).reference as? FieldReference)?.takeIf { field ->
                field.definingClass == screen.definingClass && field.type == "Ljava/lang/String;"
            }
        }.distinct()
        require(ids.size == 2) { "Bloks query and screen identifiers have changed" }

        automatic.addInstructions(0, """
            invoke-static {}, $CONFIG->hidePermissionReminders()Z
            move-result v0
            if-eqz v0, :original
            return-void
            :original
            nop
        """)
        // As in upstream #205, use the original OS request branch and callback.
        location.addInstructions(0, """
            invoke-static {}, $CONFIG->skipLocationPrimer()Z
            move-result v0
            if-eqz v0, :original
            const/4 v0, 0
            return v0
            :original
            nop
        """)
        // Match only the two NDX entry IDs, before the query or its UI is started.
        screen.addInstructions(0, """
            move-object/from16 v1, p0
            iget-object v0, v1, ${ids[0]}
            iget-object v1, v1, ${ids[1]}
            invoke-static {v0, v1}, $CONFIG->hidePermissionScreen(Ljava/lang/String;Ljava/lang/String;)Z
            move-result v0
            if-eqz v0, :original
            return-void
            :original
            nop
        """)
    }
}

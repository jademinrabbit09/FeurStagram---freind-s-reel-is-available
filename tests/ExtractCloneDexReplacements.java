import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableDexFile;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.nio.ByteBuffer;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.zip.ZipFile;

/** Removes only the already patched FeurStagram extension classes before reapplying our extension. */
class ExtractCloneDexReplacements {
    public static void main(String[] args) throws Exception {
        final String extension = "Lcom/feurstagram/extension/";
        int removedTotal = 0;
        boolean foundSettings = false;
        boolean foundUpdater = false;
        try (ZipFile apk = new ZipFile(args[0])) {
            for (var entry : Collections.list(apk.entries())) {
                if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                try (var stream = apk.getInputStream(entry)) {
                    var dex = new DexBackedDexFile(Opcodes.getDefault(), ByteBuffer.wrap(stream.readAllBytes()));
                    var keep = new ArrayList<ClassDef>();
                    int removed = 0;
                    for (var type : dex.getClasses()) {
                        if (type.getType().startsWith(extension)) {
                            removed++;
                            foundSettings |= type.getType().equals(extension + "Settings;");
                            foundUpdater |= type.getType().equals(extension + "UpdateChecker;");
                        } else {
                            keep.add(type);
                        }
                    }
                    if (removed != 0) {
                        var replacement = Path.of(args[1], entry.getName());
                        DexPool.writeTo(replacement.toString(), new ImmutableDexFile(dex.getOpcodes(), keep));
                        System.out.printf("%s: replaced %d FeurStagram classes, kept %d other classes%n",
                                entry.getName(), removed, keep.size());
                        removedTotal += removed;
                    }
                }
            }
        }
        if (!foundSettings || !foundUpdater || removedTotal == 0) {
            throw new IllegalStateException("Official clone extension was not present");
        }
    }
}

import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableDexFile;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.nio.ByteBuffer;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.zip.ZipFile;

/** Makes room for modified personal classes while retaining upstream's resolved DEX bridges. */
class ExtractCloneDexReplacements {
    private static final String EXTENSION = "Lcom/feurstagram/extension/";

    private static boolean replaces(String type, Set<String> classes) {
        return classes.stream().anyMatch(owner -> type.equals(owner + ";") || type.startsWith(owner + "$"));
    }

    public static void main(String[] args) throws Exception {
        var replacements = Arrays.stream(args).skip(2).map(name -> EXTENSION + name).collect(Collectors.toSet());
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
                        foundUpdater |= type.getType().equals(EXTENSION + "UpdateChecker;");
                        if (replaces(type.getType(), replacements)) {
                            removed++;
                            foundSettings |= type.getType().equals(EXTENSION + "Settings;");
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

import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.iface.instruction.*;
import com.android.tools.smali.dexlib2.iface.instruction.formats.ArrayPayload;
import java.nio.ByteBuffer;
import java.util.*;
import java.util.zip.ZipFile;

/** Checks inherited extension methods against the actual APK, including already resolved bridges. */
class InspectPreservedCloneExtension {
    private static final String EXTENSION = "Lcom/feurstagram/extension/";

    private static Map<String, List<String>> methods(String apkFile, Set<String> replaced) throws Exception {
        Map<String, List<String>> result = new TreeMap<>();
        try (var apk = new ZipFile(apkFile)) {
            for (var entry : Collections.list(apk.entries())) {
                if (!entry.getName().matches("classes[0-9]*\\.dex")) continue;
                try (var input = apk.getInputStream(entry)) {
                    var dex = new DexBackedDexFile(Opcodes.getDefault(), ByteBuffer.wrap(input.readAllBytes()));
                    for (var type : dex.getClasses()) {
                        String name = type.getType();
                        if (!name.startsWith(EXTENSION)) continue;
                        String family = name.substring(EXTENSION.length()).split("[$;]", 2)[0];
                        if (replaced.contains(family)) continue;
                        for (var method : type.getMethods()) {
                            if (result.put(method.toString(), instructions(method)) != null)
                                throw new IllegalStateException("Duplicate extension method " + method);
                        }
                    }
                }
            }
        }
        return result;
    }

    private static List<String> instructions(Method method) {
        var body = method.getImplementation();
        if (body == null) return List.of();
        List<String> result = new ArrayList<>();
        result.add("registers " + body.getRegisterCount());
        for (Instruction instruction : body.getInstructions()) {
            // String pool indices may be widened when APK DEX files are repacked.
            StringBuilder line = new StringBuilder(instruction.getOpcode().name().replace("CONST_STRING_JUMBO", "CONST_STRING"));
            if (instruction instanceof OneRegisterInstruction r) line.append(' ').append(r.getRegisterA());
            if (instruction instanceof TwoRegisterInstruction r) line.append(' ').append(r.getRegisterB());
            if (instruction instanceof ThreeRegisterInstruction r) line.append(' ').append(r.getRegisterC());
            if (instruction instanceof FiveRegisterInstruction r) {
                int[] registers = {r.getRegisterC(), r.getRegisterD(), r.getRegisterE(), r.getRegisterF(), r.getRegisterG()};
                line.append(' ').append(Arrays.toString(Arrays.copyOf(registers, r.getRegisterCount())));
            }
            if (instruction instanceof RegisterRangeInstruction r)
                line.append(' ').append(r.getStartRegister()).append(':').append(r.getRegisterCount());
            if (instruction instanceof ReferenceInstruction r) line.append(' ').append(r.getReference());
            if (instruction instanceof DualReferenceInstruction r) line.append(' ').append(r.getReference2());
            if (instruction instanceof WideLiteralInstruction r) line.append(' ').append(r.getWideLiteral());
            if (instruction instanceof SwitchPayload payload)
                for (var item : payload.getSwitchElements()) line.append(' ').append(item.getKey());
            if (instruction instanceof ArrayPayload payload) line.append(' ').append(payload.getArrayElements());
            result.add(line.toString());
        }
        for (var block : body.getTryBlocks())
            for (var handler : block.getExceptionHandlers()) result.add("catch " + handler.getExceptionType());
        return result;
    }

    public static void main(String[] args) throws Exception {
        Set<String> replaced = new HashSet<>(Arrays.asList(args).subList(2, args.length));
        var original = methods(args[0], replaced);
        var candidate = methods(args[1], replaced);
        if (original.isEmpty()) throw new IllegalStateException("Official Clone has no inherited extension methods");
        var changed = original.entrySet().stream().filter(e -> !e.getValue().equals(candidate.get(e.getKey())))
                .map(Map.Entry::getKey).toList();
        if (!changed.isEmpty()) throw new IllegalStateException("Changed or missing inherited extension methods: " + changed);
        System.out.println("PASS: preserved " + original.size() + " original extension method instruction sequences");
    }
}

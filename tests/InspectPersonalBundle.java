import app.morphe.patcher.patch.Patch;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.iface.reference.StringReference;
import com.android.tools.smali.dexlib2.iface.value.StringEncodedValue;
import java.nio.ByteBuffer;
import java.io.*;
import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import java.util.jar.*;
import java.util.zip.*;

/** Inspects the loaded production Patch objects and the compiled extension DEX. */
public class InspectPersonalBundle {
    static void require(boolean ok, String message) { if (!ok) throw new IllegalStateException(message); }
    static List<DexBackedDexFile> dexFiles(byte[] bytes) throws IOException {
        List<DexBackedDexFile> files = new ArrayList<>();
        if (bytes.length > 3 && bytes[0]=='d' && bytes[1]=='e' && bytes[2]=='x') {
            files.add(new DexBackedDexFile(Opcodes.getDefault(),ByteBuffer.wrap(bytes)));
        } else {
            try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(bytes))) {
                for (ZipEntry entry; (entry=zip.getNextEntry())!=null;) {
                    if (entry.getName().matches("(?:.*/)?classes[0-9]*\\.dex"))
                        files.add(new DexBackedDexFile(Opcodes.getDefault(),ByteBuffer.wrap(zip.readAllBytes())));
                }
            }
        }
        require(!files.isEmpty(),"Extension has no readable DEX");
        return files;
    }
    public static void main(String[] args) throws Exception {
        String repository=args[2], packageName=args[3], signer=args[4], version=args[5];
        List<String> requiredFeatures=Arrays.asList(args[6].split(","));
        Map<String,Map<String,Object>> inventory = new TreeMap<>();
        Set<String> policyStrings = new HashSet<>();
        boolean settingsPersonal = false;
        boolean policyPresent = false;
        try (JarFile bundle = new JarFile(args[0])) {
            for (JarEntry entry : Collections.list(bundle.entries())) {
                String name=entry.getName();
                if (!name.startsWith("com/feurstagram/patches/") || !name.endsWith("Kt.class")) continue;
                Class<?> type=Class.forName(name.replace('/','.').replace(".class",""));
                for (Method method:type.getDeclaredMethods()) {
                    if (!Modifier.isPublic(method.getModifiers()) || !Modifier.isStatic(method.getModifiers())
                        || method.getParameterCount()!=0 || !Patch.class.isAssignableFrom(method.getReturnType())) continue;
                    Patch<?> patch=(Patch<?>)method.invoke(null);
                    if (patch.getName()==null) continue;
                    require(!inventory.containsKey(patch.getName()),"Duplicate patch registration: "+patch.getName());
                    List<String> packages=new ArrayList<>();
                    for (var compatibility:patch.getCompatibility()) packages.add(compatibility.getPackageName());
                    inventory.put(patch.getName(),Map.of("name",patch.getName(),"default",patch.getDefault(),"packages",packages));
                }
            }
            JarEntry extension=bundle.getJarEntry("extensions/extension.mpe");
            require(extension!=null,"Patch bundle lacks compiled extension");
            for (DexBackedDexFile dex:dexFiles(bundle.getInputStream(extension).readAllBytes())) {
                for (ClassDef type:dex.getClasses()) {
                    if (type.getType().equals("Lcom/feurstagram/extension/personal/UpdatePolicy;")) {
                        policyPresent=true;
                        for (var field:type.getStaticFields())
                            if (field.getInitialValue() instanceof StringEncodedValue value) policyStrings.add(value.getValue());
                        for (var method:type.getMethods()) if(method.getImplementation()!=null)
                            for(var instruction:method.getImplementation().getInstructions())
                                if(instruction instanceof ReferenceInstruction reference && reference.getReference() instanceof StringReference value)
                                    policyStrings.add(value.getString());
                    }
                    if (type.getType().startsWith("Lcom/feurstagram/extension/Settings")) {
                        for(var method:type.getMethods()) if(method.getImplementation()!=null)
                            for(var instruction:method.getImplementation().getInstructions())
                                if(instruction instanceof ReferenceInstruction reference) {
                                    String target=reference.getReference().toString();
                                    require(!target.startsWith("Lcom/feurstagram/extension/UpdateChecker;->"),"Settings invokes official updater");
                                    if(target.startsWith("Lcom/feurstagram/extension/personal/PersonalUpdateChecker;->")) settingsPersonal=true;
                                }
                    }
                }
            }
        }
        for(String name:List.of("Disable Reels scrolling","Personal update safety","Personal build identity","Hide permission reminders")) {
            var patch=inventory.get(name);
            require(patch!=null,"Mandatory compiled patch missing: "+name);
            require(Boolean.TRUE.equals(patch.get("default")),"Mandatory patch default disabled: "+name);
            require(((List<?>)patch.get("packages")).contains("com.instagram.android"),"Stock input incompatible: "+name);
            require(((List<?>)patch.get("packages")).contains(packageName),"Clone input incompatible: "+name);
        }
        require(policyPresent && settingsPersonal,"Personal updater is not compiled/wired into extension");
        for(String value:List.of(repository,packageName,signer,version))
            require(policyStrings.contains(value),"Runtime/config policy mismatch: "+value);
        for(String feature:requiredFeatures)
            require(policyStrings.contains(feature),"Runtime feature gate missing: "+feature);
        require(inventory.containsKey("Debug bridge") && !Boolean.TRUE.equals(inventory.get("Debug bridge").get("default")),"Unsafe debug default");
        StringBuilder receipt=new StringBuilder();
        for(var item:inventory.values()) receipt.append(item.get("name")).append("\t").append(item.get("default")).append("\t").append(String.join(",",(List<String>)item.get("packages"))).append("\n");
        Files.writeString(Path.of(args[1]),receipt.toString());
        System.out.println("PASS: "+inventory.size()+" compiled patches; mandatory patches active, compatible and personal extension verified");
    }
}

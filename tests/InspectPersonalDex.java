import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.iface.reference.*;
import java.nio.ByteBuffer;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;

/** Checks production hooks in all final APK DEX files, not a source filename. */
public class InspectPersonalDex {
    static final String CONFIG="Lcom/feurstagram/extension/Config;";
    static final String BLOCK="Lcom/feurstagram/extension/Block;";
    static final String PERSONAL="Lcom/feurstagram/extension/personal/PersonalUpdateChecker;";
    static final String EXTENSION="Lcom/feurstagram/extension/";
    static final String RESPONSE=EXTENSION+"ResponseFilter;";
    static void require(boolean ok,String message){if(!ok)throw new IllegalStateException(message);}
    static List<String> refs(Method m){
        List<String> result=new ArrayList<>();
        if(m.getImplementation()!=null) for(var i:m.getImplementation().getInstructions())
            if(i instanceof ReferenceInstruction r)result.add(r.getReference().toString());
        return result;
    }
    static boolean beginsWithGate(Method m){
        if(m.getImplementation()==null)return false;
        var first=m.getImplementation().getInstructions().iterator().next();
        return first instanceof ReferenceInstruction r && r.getReference().toString().equals(CONFIG+"->isReelsBlocked()Z");
    }
    public static void main(String[] args)throws Exception{
        List<Method> pagers=new ArrayList<>(),refreshes=new ArrayList<>();
        Set<String> staticExtensionCalls=new HashSet<>(), extensionMethodDefinitions=new HashSet<>();
        int network=0,filters=0,personalCalls=0;
        boolean policy=false, responseFilter=false, uriBridge=false, statusBridge=false;
        boolean modernRequest=false, headersHook=false, bodyHook=false;
        try(ZipFile apk=new ZipFile(args[0])){
            for(var entry:Collections.list(apk.entries())){
                if(!entry.getName().matches("classes[0-9]*\\.dex"))continue;
                var dex=new DexBackedDexFile(Opcodes.getDefault(),ByteBuffer.wrap(apk.getInputStream(entry).readAllBytes()));
                for(ClassDef type:dex.getClasses()){
                    if(type.getType().equals(RESPONSE)) responseFilter=true;
                    if(type.getType().equals("Lcom/feurstagram/extension/personal/UpdatePolicy;"))policy=true;
                    for(Method method:type.getMethods()){
                        List<String> references=refs(method);
                        if (type.getType().equals(RESPONSE) && method.getImplementation()!=null) {
                            for (var instruction:method.getImplementation().getInstructions()) {
                                if (!(instruction instanceof ReferenceInstruction ref)
                                        || !(ref.getReference() instanceof FieldReference field)) continue;
                                if (method.getName().equals("requestUri")
                                        && instruction.getOpcode().name().equals("IGET_OBJECT")
                                        && field.getType().equals("Ljava/net/URI;")) uriBridge=true;
                                if (method.getName().equals("responseStatus")
                                        && instruction.getOpcode().name().equals("IGET")
                                        && field.getType().equals("I")) statusBridge=true;
                            }
                        }
                        if(type.getType().startsWith(EXTENSION)) {
                            extensionMethodDefinitions.add(method.toString());
                        } else if(method.getImplementation()!=null) {
                            modernRequest |= references.contains(BLOCK+"->onRequest(Ljava/net/URI;)V");
                            headersHook |= references.contains(RESPONSE+"->onResponse(Ljava/lang/Object;Ljava/lang/Object;Ljava/lang/Object;)V");
                            bodyHook |= references.contains(RESPONSE+"->onBody(Ljava/lang/Object;Ljava/lang/Object;Ljava/nio/ByteBuffer;)Ljava/nio/ByteBuffer;");
                            for(var instruction:method.getImplementation().getInstructions()) {
                                if(instruction.getOpcode().name().startsWith("INVOKE_STATIC")
                                        && instruction instanceof ReferenceInstruction ref
                                        && ref.getReference() instanceof MethodReference called
                                        && called.getDefiningClass().startsWith(EXTENSION)) {
                                    staticExtensionCalls.add(called.toString());
                                }
                            }
                        }
                        if(references.contains("ClipsViewPagerImpl_getViewAtIndex") && method.getParameterTypes().equals(List.of("I"))
                           && method.getReturnType().equals("Landroid/view/View;"))pagers.add(method);
                        if(type.getType().equals("Linstagram/features/clips/viewer/ui/ClipsSwipeRefreshLayout;")
                           && method.getName().equals("onInterceptTouchEvent") && method.getParameterTypes().equals(List.of("Landroid/view/MotionEvent;"))
                           && method.getReturnType().equals("Z"))refreshes.add(method);
                        if(!type.getType().startsWith("Lcom/feurstagram/extension/Block")){
                            if(references.contains(BLOCK+"->onRequest(Ljava/net/URI;)V")
                                    || references.contains(BLOCK+"->throwIfBlocked(Ljava/net/URI;)V"))network++;
                            if(references.contains(BLOCK+"->replaceFeedItemType(Ljava/lang/String;)Ljava/lang/String;"))filters++;
                        }
                        if(type.getType().startsWith("Lcom/feurstagram/extension/") && !type.getType().startsWith("Lcom/feurstagram/extension/UpdateChecker")){
                            for(String reference:references){
                                require(!reference.startsWith("Lcom/feurstagram/extension/UpdateChecker;->"),
                                        "Active extension still invokes official updater: "+method);
                                if(reference.startsWith(PERSONAL+"->"))personalCalls++;
                            }
                        }
                    }
                }
            }
        }
        require(pagers.size()==1 && refreshes.size()==1,"Clips fingerprint is missing or ambiguous");
        require(beginsWithGate(pagers.get(0)) && beginsWithGate(refreshes.get(0)),"Reels gates absent at actual method entry");
        require(refs(pagers.get(0)).contains("Landroidx/viewpager2/widget/ViewPager2;->setUserInputEnabled(Z)V"),"Pager input guard absent");
        require(network>0 && filters>0,"Inherited network/feed filtering hooks absent");
        require(!(modernRequest || responseFilter) || (headersHook && bodyHook && uriBridge && statusBridge),
                "Inherited response filter lost its dispatcher, request URI or HTTP status bridge");
        require(policy && personalCalls>=3,"Personal updater runtime missing or not wired");
        staticExtensionCalls.removeAll(extensionMethodDefinitions);
        require(staticExtensionCalls.isEmpty(),"App hook targets missing after overlay: "+staticExtensionCalls);
        if(args.length>1)Files.writeString(Path.of(args[1]),"reelsPager=true\nreelsRefresh=true\nresponseFiltering=true\nupstreamNetwork="+network+"\nupstreamFilter="+filters+"\npersonalUpdater=true\npersonalCalls="+personalCalls+"\n");
        System.out.println("PASS: actual Clips guards, inherited filters and personal updater call sites in final APK DEX");
    }
}

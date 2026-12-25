import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.OffsetInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.OneRegisterInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.FiveRegisterInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.TwoRegisterInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.Instruction;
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
    static final String ELIGIBLE=CONFIG+"->contactNuxEligible(Z)Ljava/lang/Boolean;";
    static final String ADD_STEP=CONFIG+"->addAutomaticStep(Ljava/util/Collection;Ljava/lang/Object;Ljava/lang/Enum;)Z";
    static String ref(Instruction i) {
        return i instanceof ReferenceInstruction r ? r.getReference().toString() : "";
    }
    static void verifyOnboarding(Method request, Method response) {
        var body=request.getImplementation();
        var code=new ArrayList<Instruction>();
        body.getInstructions().forEach(code::add);
        int key=-1, push=-1;
        for (int i=0;i<code.size();i++) {
            if(ref(code.get(i)).equals("ci_nux_eligible"))key=i;
            if(ref(code.get(i)).equals("push_permission_requested"))push=i;
        }
        require(key>=2 && push>=2 && ref(code.get(key-2)).equals(ELIGIBLE)
                && code.get(key-2) instanceof FiveRegisterInstruction call && call.getRegisterCount()==1
                && call.getRegisterC()==body.getRegisterCount()-1
                && ref(code.get(push-2)).equals("Ljava/lang/Boolean;->valueOf(Z)Ljava/lang/Boolean;")
                && code.get(push-2) instanceof FiveRegisterInstruction other && other.getRegisterC()==body.getRegisterCount()-2
                && code.get(key+1) instanceof FiveRegisterInstruction write
                && write.getRegisterD()==((OneRegisterInstruction)code.get(key-1)).getRegisterA()
                && write.getRegisterE()==((OneRegisterInstruction)code.get(key)).getRegisterA(),
                "Contact eligibility must only change the contacts field");
        require(refs(request).stream().anyMatch(s -> s.startsWith(response.getDefiningClass()+"-><init>(")),
                "Missing onboarding callback link");
        code.clear();
        response.getImplementation().getInstructions().forEach(code::add);
        for(int i=1;i<code.size();i++) if(ref(code.get(i)).equals(ADD_STEP)) {
            var field=code.get(i-1);
            require(field.getOpcode().name().equals("IPUT_OBJECT") && field instanceof TwoRegisterInstruction store
                    && code.get(i).getOpcode().name().equals("INVOKE_STATIC")
                    && code.get(i) instanceof FiveRegisterInstruction add && add.getRegisterCount()==3
                    && add.getRegisterD()==store.getRegisterB() && add.getRegisterE()==store.getRegisterA()
                    && code.subList(i+1,Math.min(i+6,code.size())).stream().anyMatch(insn ->
                        ref(insn).equals("Ljava/util/List;->isEmpty()Z") &&
                        insn instanceof FiveRegisterInstruction check && check.getRegisterC()==add.getRegisterC()),
                    "Contact response filter lost the original empty-list branch");
        }
    }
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
    static void verifyReminderGuard(Method m,String hook,boolean screen,boolean location){
        var code = m.getImplementation().getInstructions().iterator();
        if(screen) {
            require(code.next().getOpcode().name().equals("MOVE_OBJECT_FROM16"),"Missing screen receiver");
            var fields = new HashSet<String>();
            for(int i=0;i<2;i++){
                var load=code.next();
                require(load.getOpcode().name().equals("IGET_OBJECT") && load instanceof ReferenceInstruction r
                        && r.getReference() instanceof FieldReference f && f.getType().equals("Ljava/lang/String;")
                        && f.getDefiningClass().equals(m.getDefiningClass()) && fields.add(f.getName()),
                        "Missing distinct screen ID reads");
            }
        }
        var call=code.next();
        require(call.getOpcode().name().equals("INVOKE_STATIC") && call instanceof ReferenceInstruction r
                && r.getReference().toString().equals(CONFIG+"->"+hook),"Missing reminder hook on "+m);
        var result=code.next();
        var branch=code.next();
        require(result.getOpcode().name().equals("MOVE_RESULT") && branch.getOpcode().name().equals("IF_EQZ")
                && ((OneRegisterInstruction)result).getRegisterA()==((OneRegisterInstruction)branch).getRegisterA()
                && ((OffsetInstruction)branch).getCodeOffset()==(location?4:3),"Wrong reminder branch on "+m);
        if(location) {
            var zero=code.next();
            require(zero instanceof com.android.tools.smali.dexlib2.iface.instruction.NarrowLiteralInstruction literal
                    && literal.getNarrowLiteral()==0,"Location primer must return false");
        }
        require(code.next().getOpcode().name().equals(location?"RETURN":"RETURN_VOID")
                && code.next().getOpcode().name().equals("NOP") && code.hasNext(),"Original path lost on "+m);
    }
    public static void main(String[] args)throws Exception{
        List<Method> pagers=new ArrayList<>(),refreshes=new ArrayList<>();
        List<Method> contacts=new ArrayList<>(),primers=new ArrayList<>(),screens=new ArrayList<>();
        List<Method> requests=new ArrayList<>(),responses=new ArrayList<>();
        int requestHooks=0, responseHooks=0;
        Set<String> resumeCalls=new HashSet<>(),ids=new HashSet<>();
        int reminderHooks=0;
        boolean schedule=false, notify=false, tap=false, job=false, route=false, testRoute=false;
        Method automatic=null;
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
                        if (type.getType().startsWith(EXTENSION+"personal/UpdateJob")) {
                            schedule |= references.stream().anyMatch(s -> s.startsWith("Landroid/app/job/JobScheduler;->schedule("));
                            notify |= references.stream().anyMatch(s -> s.startsWith("Landroid/app/NotificationManager;->notify("));
                            job |= references.stream().anyMatch(s -> s.startsWith(PERSONAL+"->backgroundCheck("));
                        }
                        if (type.getType().startsWith(EXTENSION+"personal/UpdateActivity")) {
                            tap |= references.stream().anyMatch(s -> s.startsWith(PERSONAL+"->onTap("));
                        }
                        if (type.getType().equals(PERSONAL)) {
                            route |= references.stream().anyMatch(s -> s.startsWith(EXTENSION+"personal/UpdateJob;->notifyOnce("));
                            testRoute |= references.stream().anyMatch(s -> s.startsWith(EXTENSION+"personal/UpdateJob;->notifyTest("));
                        }
                        if(type.getType().equals(CONFIG)) {
                            for(String s:references) if(s.equals("com.bloks.www.bloks.ig.ndx.ci.entry.screen")
                                    || s.equals("com.bloks.www.bloks.ig.ndx.ls.entry.screen")) ids.add(s);
                        } else if (!type.getType().startsWith(EXTENSION)) {
                            if(method.getName().equals("onResume")) resumeCalls.addAll(references);
                            if(references.contains("GetOnboardingNuxEligibility") && references.contains("ci_nux_eligible"))
                                requests.add(method);
                            if(references.contains("messages-only-push-only") && references.contains("renux")
                                    && references.contains("onboarding") && references.contains("push-only")) responses.add(method);
                            requestHooks+=Collections.frequency(references,ELIGIBLE);
                            responseHooks+=Collections.frequency(references,ADD_STEP);
                            if(references.contains("ci_modal_impression") &&
                                    method.getParameterTypes().equals(List.of("Ljava/lang/Integer;","Z","Z","Z"))) contacts.add(method);
                            if(type.getType().equals("Lcom/instagram/location/impl/LocationPluginImpl;")
                                    && method.getName().equals("shouldUseDevicePermissionKit") && method.getReturnType().equals("Z")) primers.add(method);
                            if(references.contains("BloksScreenQuery.openScreen") && references.contains("BloksScreenQuery.parallelFetch")) screens.add(method);
                            if(references.contains(CONFIG+"->hidePermissionReminders()Z")) {
                                reminderHooks++;
                                verifyReminderGuard(method,"hidePermissionReminders()Z",false,false);
                                automatic=method;
                            }
                        }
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
        require(requests.size()==1 && responses.size()==1 && requestHooks==1 && responseHooks==1 &&
                refs(requests.get(0)).contains(ELIGIBLE) && refs(responses.get(0)).contains(ADD_STEP),
                "Automatic contact invitation gates missing or ambiguous");
        verifyOnboarding(requests.get(0),responses.get(0));
        require(reminderHooks==1 && contacts.size()==1 && resumeCalls.contains(automatic.toString())
                && refs(automatic).contains(contacts.get(0).toString()),"Scheduled contacts reminder guard missing or ambiguous");
        require(primers.size()==1 && screens.size()==1 && ids.size()==2,"Location or NDX reminder targets changed");
        verifyReminderGuard(primers.get(0),"skipLocationPrimer()Z",false,true);
        verifyReminderGuard(screens.get(0),"hidePermissionScreen(Ljava/lang/String;Ljava/lang/String;)Z",true,false);
        require(pagers.size()==1 && refreshes.size()==1,"Clips fingerprint is missing or ambiguous");
        require(beginsWithGate(pagers.get(0)) && beginsWithGate(refreshes.get(0)),"Reels gates absent at actual method entry");
        require(refs(pagers.get(0)).contains("Landroidx/viewpager2/widget/ViewPager2;->setUserInputEnabled(Z)V"),"Pager input guard absent");
        require(network>0 && filters>0,"Inherited network/feed filtering hooks absent");
        require(!(modernRequest || responseFilter) || (headersHook && bodyHook && uriBridge && statusBridge),
                "Inherited response filter lost its dispatcher, request URI or HTTP status bridge");
        require(policy && personalCalls>=3,"Personal updater runtime missing or not wired");
        require(schedule && notify && job && tap && route && testRoute,"Update notification job, delivery or tap handler is missing");
        staticExtensionCalls.removeAll(extensionMethodDefinitions);
        require(staticExtensionCalls.isEmpty(),"App hook targets missing after overlay: "+staticExtensionCalls);
        if(args.length>1)Files.writeString(Path.of(args[1]),"reelsPager=true\nreelsRefresh=true\nresponseFiltering=true\npermissionReminders=true\nupstreamNetwork="+network+"\nupstreamFilter="+filters+"\npersonalUpdater=true\npersonalCalls="+personalCalls+"\n");
        System.out.println("PASS: contact eligibility, invitation filtering, permission reminders, Clips guards, inherited filters and personal updater in final APK DEX");
    }
}

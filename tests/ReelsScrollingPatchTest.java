import java.lang.reflect.*;
import java.util.*;
import app.morphe.patcher.util.proxy.mutableTypes.MutableMethod;
import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.iface.instruction.*;
import com.android.tools.smali.dexlib2.iface.reference.*;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.instruction.*;
import com.android.tools.smali.dexlib2.immutable.reference.*;

/** Executes the emitted DEX guard on a small register machine.
 * Android's pager is represented only at the setUserInputEnabled boundary.
 * Requires Morphe CLI and compiled patch classes on the classpath.
 */
class ReelsScrollingPatchTest {
    static final String OWNER = "LX/ClipsPager;";
    static final String PAGER = "Landroidx/viewpager2/widget/ViewPager2;";
    static final String CONFIG = "Lcom/feurstagram/extension/Config;";
    static int passed, failed;
    static class Pager { boolean input = true; }
    static class Result { boolean original; Integer returned; }

    public static void main(String[] args) throws Exception {
        run("blocked viewer disables paging but reaches original video body", () -> {
            var pager = new Pager();
            var method = method("getView", "Landroid/view/View;", "I", 6);
            patch(method, "blockReelsUserInput", new ImmutableFieldReference(OWNER,"pager",PAGER));
            var result = execute(method, true, pager);
            check(!pager.input, "blocked viewer still accepts paging");
            check(result.original, "current video body was skipped");
        });
        run("unblocked viewer keeps paging and original body", () -> {
            var pager = new Pager();
            var method = method("getView", "Landroid/view/View;", "I", 6);
            patch(method, "blockReelsUserInput", new ImmutableFieldReference(OWNER,"pager",PAGER));
            var result = execute(method, false, pager);
            check(pager.input && result.original, "unblocked viewer changed");
        });
        run("null pager falls through without crashing", () -> {
            var method = method("getView", "Landroid/view/View;", "I", 6);
            patch(method, "blockReelsUserInput", new ImmutableFieldReference(OWNER,"pager",PAGER));
            check(execute(method, true, null).original, "null pager lost original body");
        });
        run("blocked refresh returns false before original handler", () -> {
            var method = method("onInterceptTouchEvent", "Z", "Landroid/view/MotionEvent;", 4);
            patch(method, "blockReelsRefresh", null);
            var result = execute(method, true, new Pager());
            check(result.returned != null && result.returned == 0 && !result.original,
                  "blocked refresh still reaches original handler");
        });
        run("unblocked refresh keeps original handler", () -> {
            var method = method("onInterceptTouchEvent", "Z", "Landroid/view/MotionEvent;", 4);
            patch(method, "blockReelsRefresh", null);
            check(execute(method, false, new Pager()).original, "unblocked refresh was intercepted");
        });
        run("large receiver register preserves both input parameters", () -> {
            var pager = new Pager();
            var method = method("getView", "Landroid/view/View;", "I", 22);
            patch(method, "blockReelsUserInput", new ImmutableFieldReference(OWNER,"pager",PAGER));
            var result = execute(method, true, pager);
            check(!pager.input && result.original, "high receiver register failed");
        });
        run("insufficient pager locals fail before changing bytecode", () -> {
            var method = method("getView", "Landroid/view/View;", "I", 3);
            expectRejected(method, "blockReelsUserInput", new ImmutableFieldReference(OWNER,"pager",PAGER));
        });
        run("insufficient refresh locals fail before changing bytecode", () -> {
            var method = method("onInterceptTouchEvent", "Z", "Landroid/view/MotionEvent;", 2);
            expectRejected(method, "blockReelsRefresh", null);
        });
        System.out.println("Results: "+passed+" passed, "+failed+" failed");
        if(failed > 0) System.exit(1);
    }
    interface Test { void invoke() throws Exception; }
    static void run(String name, Test body) {
        try {body.invoke();passed++;System.out.println("PASS "+name);}
        catch(Throwable error){failed++;System.out.println("FAIL "+name+": "+error);}
    }
    static void check(boolean value, String message) {
        if(!value)throw new AssertionError(message);
    }
    static MutableMethod method(String name,String result,String parameter,int registers) {
        return new MutableMethod(new ImmutableMethod(OWNER,name,
            List.of(new ImmutableMethodParameter(parameter,Set.of(),null)),result,
            AccessFlags.PUBLIC.getValue(),Set.of(),Set.of(),
            new ImmutableMethodImplementation(registers,
                List.of(new ImmutableInstruction21c(Opcode.CONST_STRING,0,
                    new ImmutableStringReference("original_body"))),List.of(),List.of())));
    }
    static void patch(MutableMethod method,String helper,FieldReference field) throws Exception {
        Class<?> patchClass;
        try {patchClass=Class.forName("com.feurstagram.patches.reels.DisableReelsScrollingPatchKt");}
        catch(ClassNotFoundException baseline) {return;} // Run baseline bytecode unchanged for RED.
        try {
            if(field==null)patchClass.getMethod(helper,MutableMethod.class).invoke(null,method);
            else patchClass.getMethod(helper,MutableMethod.class,FieldReference.class).invoke(null,method,field);
        } catch(InvocationTargetException error) {
            if(error.getCause() instanceof Exception cause)throw cause;
            throw error;
        }
    }
    static void expectRejected(MutableMethod method,String helper,FieldReference field) throws Exception {
        int before=method.getImplementation().getInstructions().size();
        boolean rejected=false;
        try {patch(method,helper,field);} catch(RuntimeException expected) {rejected=true;}
        check(rejected,"unsafe scratch registers were accepted");
        check(method.getImplementation().getInstructions().size()==before,"failed guard partially changed method");
    }
    static Result execute(MutableMethod method,boolean blocked,Pager pager) {
        var instructions=method.getImplementation().getInstructions();
        Map<Integer,Integer> byAddress=new HashMap<>();
        int address=0;
        for(int index=0;index<instructions.size();index++){
            byAddress.put(address,index);address+=instructions.get(index).getCodeUnits();
        }
        Object[] registers=new Object[method.getImplementation().getRegisterCount()];
        int receiver=registers.length-2;
        Object viewer=new Object(), argument=new Object();
        registers[receiver]=viewer;registers[receiver+1]=argument;
        Object lastResult=null;
        var result=new Result();
        int pc=0,steps=0;
        while(pc<instructions.size() && steps++<40) {
            var instruction=instructions.get(pc);
            int next=pc+1;
            if(instruction.getOpcode()==Opcode.CONST_STRING &&
                ((StringReference)((ReferenceInstruction)instruction).getReference()).getString().equals("original_body")){
                result.original=true;break;
            }
            switch(instruction.getOpcode()){
                case INVOKE_STATIC -> {
                    var ref=(MethodReference)((ReferenceInstruction)instruction).getReference();
                    check(ref.getDefiningClass().equals(CONFIG)&&ref.getName().equals("isReelsBlocked"),"wrong restriction");
                    lastResult=blocked?1:0;
                }
                case MOVE_RESULT -> registers[((OneRegisterInstruction)instruction).getRegisterA()]=lastResult;
                case IF_EQZ -> {
                    Object value=registers[((OneRegisterInstruction)instruction).getRegisterA()];
                    if(value==null || value instanceof Integer n && n==0) {
                        int here=0;for(int index=0;index<pc;index++)here+=instructions.get(index).getCodeUnits();
                        next=byAddress.get(here+((OffsetInstruction)instruction).getCodeOffset());
                    }
                }
                case MOVE_OBJECT_FROM16 -> {
                    var move=(TwoRegisterInstruction)instruction;
                    registers[move.getRegisterA()]=registers[move.getRegisterB()];
                }
                case IGET_OBJECT -> {
                    var get=(TwoRegisterInstruction)instruction;
                    check(registers[get.getRegisterB()]==viewer,"wrong pager receiver");
                    var ref=(FieldReference)((ReferenceInstruction)instruction).getReference();
                    check(ref.getDefiningClass().equals(OWNER)&&ref.getName().equals("pager")&&ref.getType().equals(PAGER),"wrong pager field");
                    registers[get.getRegisterA()]=pager;
                }
                case CONST_4 -> registers[((OneRegisterInstruction)instruction).getRegisterA()]=
                    ((NarrowLiteralInstruction)instruction).getNarrowLiteral();
                case INVOKE_VIRTUAL -> {
                    var call=(FiveRegisterInstruction)instruction;
                    var ref=(MethodReference)((ReferenceInstruction)instruction).getReference();
                    check(ref.getDefiningClass().equals(PAGER)&&ref.getName().equals("setUserInputEnabled")&&
                          ref.getParameterTypes().equals(List.of("Z"))&&ref.getReturnType().equals("V"),"wrong input API");
                    check(call.getRegisterCount()==2,"wrong input argument count");
                    ((Pager)registers[call.getRegisterC()]).input=
                        ((Integer)registers[call.getRegisterD()])!=0;
                }
                case RETURN -> {
                    result.returned=(Integer)registers[((OneRegisterInstruction)instruction).getRegisterA()];
                    check(registers[receiver]==viewer&&registers[receiver+1]==argument,"input parameters overwritten");
                    return result;
                }
                case NOP -> {}
                default -> throw new AssertionError("Unsupported emitted instruction "+instruction.getOpcode());
            }
            pc=next;
        }
        check(registers[receiver]==viewer&&registers[receiver+1]==argument,"input parameters overwritten");
        check(steps<40,"guard did not terminate");
        return result;
    }
}

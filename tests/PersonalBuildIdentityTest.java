import java.io.StringReader;
import java.io.StringWriter;
import java.lang.reflect.InvocationTargetException;
import java.util.LinkedHashMap;
import java.util.Map;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;
import org.xml.sax.InputSource;

/** Runs the actual compiled Kotlin manifest transformation, with real DOM inputs. */
public final class PersonalBuildIdentityTest {
    private static final String SOURCE = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private static final String UPSTREAM = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private static final String TAG = "v451-0-0-20-80";
    private static final int CODE = 385611396;
    private static final String BASE_VERSION = "451.0.0.20.80";
    private static int passed;

    public static void main(String[] args) throws Exception {
        test("stock Instagram version receives complete personal build identity", () -> {
            Document document = stock();
            stamp(document, CODE, SOURCE, TAG, UPSTREAM);
            Element root = document.getDocumentElement();
            equal(root.getAttribute("android:versionCode"), "385611396", "Increasing versionCode was not stamped");
            equal(root.getAttribute("android:versionName"), "451.0.0.20.80-personal.2.0.0", "Personal versionName was not stamped");
            equal(root.getAttribute("package"), "com.instagram.android", "Input package was unexpectedly changed");
            Element application = (Element) root.getElementsByTagName("application").item(0);
            equal(application.getAttribute("android:label"), "Instagram", "Application attribute was changed");
            Map<String, String> markers = metadata(application);
            equal(markers.get("unrelated.setting"), "keep", "Existing nonpersonal metadata was lost");
            equal(markers.get("feur.personal.repository"), "jademinrabbit09/FeurStagram---freind-s-reel-is-available", "Repository marker");
            equal(markers.get("feur.personal.patchVersion"), "2.0.0", "Patch version marker");
            equal(markers.get("feur.personal.sourceCommit"), SOURCE, "Source marker");
            equal(markers.get("feur.personal.upstreamTag"), TAG, "Upstream tag marker");
            equal(markers.get("feur.personal.upstreamCommit"), UPSTREAM, "Upstream commit marker");
            equal(markers.get("feur.personal.features"), "dm-single-reel,dm-return,reels-tab-block,explore-block,stories-notes-account-access,upstream-ad-block", "Feature marker");
            equal(markers.size(), 7, "Exactly six personal markers should be added");
            Element job = (Element) application.getElementsByTagName("service").item(0);
            equal(job.getAttribute("android:name"), "com.feurstagram.extension.personal.UpdateJob", "Job service");
            equal(job.getAttribute("android:permission"), "android.permission.BIND_JOB_SERVICE", "System-bound only");
            Element tap = (Element) application.getElementsByTagName("activity").item(1);
            equal(tap.getAttribute("android:name"), "com.feurstagram.extension.personal.UpdateActivity", "Tap activity");
            equal(tap.getAttribute("android:exported"), "false", "Private notification activity");
        });
        test("valid base version regex matches numeric dots rather than literal backslashes", () -> {
            Document document = stock();
            stamp(document, CODE, SOURCE, "v451-0-0-20-80-1", UPSTREAM);
            equal(document.getDocumentElement().getAttribute("android:versionName"), "451.0.0.20.80-personal.2.0.0", "Dotted stock version rejected");
        });
        for (String version : new String[]{"451a0a0a20a80", "451\\0\\0\\20\\80", "451.0.0.20", "451.0.0.20.80.1",
                "451.0.0.20.80-personal.2.0.0", "", "451.0.0.20.80 "}) {
            test("malformed or already patched base version rejected " + version, () -> {
                Document document = stock(); document.getDocumentElement().setAttribute("android:versionName", version);
                rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
            });
        }
        test("missing base version is rejected without mutation", () -> {
            Document document = stock(); document.getDocumentElement().removeAttribute("android:versionName");
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        for (int code : new int[]{385611395, 0, -1, 2100000001}) {
            test("candidate versionCode outside the configured range rejected " + code,
                    () -> rejectedUnchanged(stock(), code, SOURCE, TAG, UPSTREAM));
        }
        test("candidate versionCode equal to the input is rejected without mutation", () -> {
            Document document = stock(); document.getDocumentElement().setAttribute("android:versionCode", "385611396");
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("candidate versionCode below the input is rejected without mutation", () -> {
            Document document = stock(); document.getDocumentElement().setAttribute("android:versionCode", "385611397");
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        for (String value : new String[]{"", "385611395.5", "not-a-number"}) {
            test("malformed input versionCode rejected " + value, () -> {
                Document document = stock(); document.getDocumentElement().setAttribute("android:versionCode", value);
                rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
            });
        }
        for (String sha : new String[]{"", "a".repeat(39), "a".repeat(41), "A".repeat(40), "g".repeat(40)}) {
            test("invalid source commit rejected " + sha, () -> rejectedUnchanged(stock(), CODE, sha, TAG, UPSTREAM));
            test("invalid upstream commit rejected " + sha, () -> rejectedUnchanged(stock(), CODE, SOURCE, TAG, sha));
        }
        for (String tag : new String[]{"", "451-0-0-20-80", "v451-0-0-20", "v451-0-0-20-80-1-2", "../v451-0-0-20-80",
                "v451.0.0.20.80", "v451-0-0-20-80 "}) {
            test("invalid upstream tag rejected " + tag, () -> rejectedUnchanged(stock(), CODE, SOURCE, tag, UPSTREAM));
        }
        test("input personal marker is rejected before changing either version field", () -> {
            Document document = stock(); addMarker(document, "feur.personal.repository", "untrusted");
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("duplicate input personal markers are rejected without mutation", () -> {
            Document document = stock(); addMarker(document, "feur.personal.sourceCommit", SOURCE);
            addMarker(document, "feur.personal.sourceCommit", UPSTREAM);
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("unknown personal marker is rejected without mutation", () -> {
            Document document = stock(); addMarker(document, "feur.personal.unrecognized", "untrusted");
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("missing application is rejected before changing either version field", () -> {
            Document document = stock(); Element root = document.getDocumentElement();
            root.removeChild(root.getElementsByTagName("application").item(0));
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("ambiguous application is rejected before changing either version field", () -> {
            Document document = stock(); document.getDocumentElement().appendChild(document.createElement("application"));
            rejectedUnchanged(document, CODE, SOURCE, TAG, UPSTREAM);
        });
        test("replaying the identity transformation is rejected without mutation", () -> {
            Document document = stock(); stamp(document, CODE, SOURCE, TAG, UPSTREAM);
            rejectedUnchanged(document, CODE + 1, SOURCE, TAG, UPSTREAM);
        });
        System.out.println("PASS: " + passed + " actual Kotlin personal build identity tests");
    }

    private interface Checked { void run() throws Exception; }
    private static void test(String name, Checked body) throws Exception {
        try { body.run(); passed++; }
        catch (Throwable error) { throw new AssertionError(name, error); }
    }
    private static Document stock() throws Exception {
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance(); factory.setNamespaceAware(true);
        return factory.newDocumentBuilder().parse(new InputSource(new StringReader(
                "<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\" package=\"com.instagram.android\""
                + " android:versionCode=\"385611395\" android:versionName=\"" + BASE_VERSION + "\">"
                + "<uses-permission android:name=\"android.permission.INTERNET\"/>"
                + "<application android:label=\"Instagram\"><meta-data android:name=\"unrelated.setting\" android:value=\"keep\"/>"
                + "<activity android:name=\"MainActivity\"/></application></manifest>")));
    }
    private static void stamp(Document document, int versionCode, String source, String tag, String upstream) throws Exception {
        Class<?> production = Class.forName("com.feurstagram.patches.personal.PersonalBuildPatchKt");
        try {
            production.getMethod("stampPersonalBuildIdentity", Document.class, int.class, String.class, String.class, String.class)
                    .invoke(null, document, versionCode, source, tag, upstream);
        } catch (NoSuchMethodException missingHelper) {
            // The baseline leaves the actual document untouched, making the behavioral assertion RED.
        } catch (InvocationTargetException error) {
            if (error.getCause() instanceof Exception cause) throw cause;
            if (error.getCause() instanceof Error cause) throw cause;
            throw error;
        }
    }
    private static void rejectedUnchanged(Document document, int versionCode, String source, String tag, String upstream) throws Exception {
        String before = xml(document);
        try { stamp(document, versionCode, source, tag, upstream); }
        catch (IllegalArgumentException expected) {
            equal(xml(document), before, "Rejected input was partially changed");
            return;
        }
        throw new AssertionError("Unsafe manifest or build values were accepted");
    }
    private static String xml(Document document) throws Exception {
        StringWriter output = new StringWriter();
        TransformerFactory.newInstance().newTransformer().transform(new DOMSource(document), new StreamResult(output));
        return output.toString();
    }
    private static Map<String, String> metadata(Element application) {
        Map<String, String> result = new LinkedHashMap<>(); NodeList nodes = application.getElementsByTagName("meta-data");
        for (int i = 0; i < nodes.getLength(); i++) {
            Element item = (Element) nodes.item(i); String name = item.getAttribute("android:name");
            if (result.put(name, item.getAttribute("android:value")) != null) throw new AssertionError("Duplicate output marker " + name);
        }
        return result;
    }
    private static void addMarker(Document document, String name, String value) {
        Element item = document.createElement("meta-data"); item.setAttribute("android:name", name); item.setAttribute("android:value", value);
        document.getDocumentElement().getElementsByTagName("application").item(0).appendChild(item);
    }
    private static void equal(Object actual, Object expected, String message) {
        if (!expected.equals(actual)) throw new AssertionError(message + ": expected " + expected + ", got " + actual);
    }
}

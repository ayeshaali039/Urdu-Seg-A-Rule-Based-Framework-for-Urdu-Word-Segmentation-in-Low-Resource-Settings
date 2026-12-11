import com.unlptk.tokenizer.UrduWordTokenizer;

import java.io.BufferedWriter;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.*;

/**
 * Batch driver for the UNLT word tokenizer (Shafi et al., 2023; https://github.com/UCREL/UNLT).
 * UNLT's own Main.java tokenizes one hard-coded sentence; this driver tokenizes a file with one
 * comment per line and writes one line per comment, tokens separated by TAB (UNLT's multi-word
 * tokens contain spaces, so a space cannot be the separator). UNLT itself is not changed.
 *
 *   java -Dfile.encoding=UTF-8 -jar unlt_batch.jar input.txt output.txt [timeout_seconds]
 *
 * - Resumes: if output.txt already holds k complete lines, tokenization continues with line k+1.
 * - Time limit: a comment that takes longer than timeout_seconds (default 60) is written as
 *   whitespace-split tokens and counted as a timeout. A comment on which UNLT raises an error is
 *   written the same way and counted as a failure. Both are listed in output.txt.log.
 *   (UNLT's tokenize() keeps no mutable state between calls, so abandoning a slow call is safe.)
 */
public class UNLTBatch {
    /** UNLT splits some tokens with charAt(), which can cut an emoji (a surrogate pair) in half.
     *  A half emoji cannot be written as UTF-8, so it is removed here; run_unlt.py then restores the
     *  emoji from the original comment as a separate token (like other characters UNLT deletes). */
    static String dropBrokenSurrogates(String t) {
        StringBuilder b = new StringBuilder(t.length());
        for (int i = 0; i < t.length(); i++) {
            char c = t.charAt(i);
            if (Character.isHighSurrogate(c)) {
                if (i + 1 < t.length() && Character.isLowSurrogate(t.charAt(i + 1))) {
                    b.append(c).append(t.charAt(i + 1)); i++;
                }
            } else if (!Character.isLowSurrogate(c)) {
                b.append(c);
            }
        }
        return b.toString();
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 1 && args[0].equals("--selftest")) {
            String smile = new String(Character.toChars(0x1F600));
            System.out.println(dropBrokenSurrogates("a" + smile.charAt(0)).equals("a")
                    && dropBrokenSurrogates(smile.charAt(1) + "b").equals("b")
                    && dropBrokenSurrogates("x" + smile + "y").equals("x" + smile + "y") ? "selftest ok" : "selftest FAILED");
            return;
        }
        if (args.length < 2) {
            System.err.println("usage: java -jar unlt_batch.jar input.txt output.txt [timeout_seconds]");
            System.exit(1);
        }
        long timeout = args.length > 2 ? Long.parseLong(args[2]) : 60;
        List<String> lines = Files.readAllLines(Paths.get(args[0]), StandardCharsets.UTF_8);
        Path outPath = Paths.get(args[1]);
        Path logPath = Paths.get(args[1] + ".log");
        int done = 0;
        if (Files.exists(outPath)) {
            byte[] bytes = Files.readAllBytes(outPath);
            int lastNl = -1;
            for (int i = 0; i < bytes.length; i++) if (bytes[i] == '\n') { done++; lastNl = i; }
            if (lastNl + 1 < bytes.length) {          // drop a half-written last line
                byte[] keep = new byte[lastNl + 1];
                System.arraycopy(bytes, 0, keep, 0, lastNl + 1);
                Files.write(outPath, keep);
            }
            if (done > lines.size()) done = lines.size();
        }
        PrintStream realOut = System.out;
        realOut.println(done > 0 ? "resuming at comment " + (done + 1) + " of " + lines.size()
                                 : "starting, " + lines.size() + " comments");
        // UNLT prints progress messages for every comment; silence them.
        System.setOut(new PrintStream(new OutputStream() { public void write(int b) { } }, true, "UTF-8"));
        final UrduWordTokenizer uwt = UrduWordTokenizer.getInstance();
        realOut.println("UNLT loaded, time limit " + timeout + " s per comment");

        ThreadFactory daemon = r -> { Thread t = new Thread(r); t.setDaemon(true); return t; };
        ExecutorService ex = Executors.newSingleThreadExecutor(daemon);
        int fails = 0, timeouts = 0;
        long t0 = System.currentTimeMillis();
        try (BufferedWriter w = Files.newBufferedWriter(outPath, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.APPEND);
             BufferedWriter log = Files.newBufferedWriter(logPath, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.APPEND)) {
            for (int n = done; n < lines.size(); n++) {
                final String text = lines.get(n).replace("﻿", "").trim();
                String out;
                if (text.isEmpty()) {
                    out = "";
                } else {
                    Future<List<String>> fut = ex.submit(() -> uwt.tokenize(text));
                    try {
                        List<String> toks = fut.get(timeout, TimeUnit.SECONDS);
                        List<String> clean = new ArrayList<String>();
                        for (String t : toks) {
                            String s = dropBrokenSurrogates(t).replace('\t', ' ').replace('\n', ' ').replace('\r', ' ').trim();
                            if (!s.isEmpty()) clean.add(s);
                        }
                        out = String.join("\t", clean);
                    } catch (TimeoutException e) {
                        fut.cancel(true);
                        ex.shutdownNow();
                        ex = Executors.newSingleThreadExecutor(daemon);   // abandon the slow call
                        timeouts++;
                        log.write("timeout\t" + (n + 1)); log.newLine(); log.flush();
                        realOut.println("  comment " + (n + 1) + ": over " + timeout + " s, written as whitespace tokens");
                        out = dropBrokenSurrogates(String.join("\t", text.split("\\s+")));
                    } catch (ExecutionException e) {
                        fails++;
                        log.write("error\t" + (n + 1) + "\t" + e.getCause()); log.newLine(); log.flush();
                        out = dropBrokenSurrogates(String.join("\t", text.split("\\s+")));
                    }
                }
                w.write(out);
                w.newLine();
                w.flush();
                if ((n + 1) % 50 == 0)
                    realOut.println((n + 1) + " / " + lines.size() + " comments ("
                            + (System.currentTimeMillis() - t0) / 1000 + " s)");
            }
        }
        realOut.println("done: " + lines.size() + " comments (" + (lines.size() - done) + " in this run), "
                + fails + " errors, " + timeouts + " timeouts, "
                + (System.currentTimeMillis() - t0) / 1000 + " s -> " + args[1]);
        System.exit(0);
    }
}

package io.github.rirannda.sumi;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Intent;
import android.net.Uri;
import android.util.Base64;

import androidx.activity.result.ActivityResult;
import androidx.documentfile.provider.DocumentFile;

import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

@CapacitorPlugin(name = "FolderPicker")
public class FolderPickerPlugin extends Plugin {
    private static final int MAX_FILES = 300;
    private static final int MAX_FILE_BYTES = 10 * 1024 * 1024;
    private static final Set<String> SKIP_DIRS = new HashSet<>(
            Arrays.asList(".git", "node_modules", "__pycache__", ".venv", "dist", "build")
    );
    private static final Set<String> BINARY_EXTS = new HashSet<>(
            Arrays.asList("png", "jpg", "jpeg", "gif", "webp", "bmp", "pdf", "ttf", "otf", "woff", "woff2")
    );

    @PluginMethod
    public void pickFolder(PluginCall call) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        intent.addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION |
                Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
        );
        startActivityForResult(call, intent, "handleFolderPicked");
    }

    @ActivityCallback
    private void handleFolderPicked(PluginCall call, ActivityResult result) {
        if (call == null) {
            return;
        }
        if (result.getResultCode() != Activity.RESULT_OK || result.getData() == null) {
            JSObject ret = new JSObject();
            ret.put("canceled", true);
            call.resolve(ret);
            return;
        }

        Uri treeUri = result.getData().getData();
        if (treeUri == null) {
            JSObject ret = new JSObject();
            ret.put("canceled", true);
            call.resolve(ret);
            return;
        }

        new Thread(() -> {
            try {
                DocumentFile root = DocumentFile.fromTreeUri(getContext(), treeUri);
                if (root == null || !root.isDirectory()) {
                    call.reject("フォルダーを読み込めませんでした");
                    return;
                }

                ContentResolver resolver = getContext().getContentResolver();
                JSArray files = new JSArray();
                int[] count = new int[]{0};
                collectFiles(resolver, root, "", files, count);

                JSObject ret = new JSObject();
                ret.put("canceled", false);
                ret.put("folderName", root.getName() != null ? root.getName() : "Project");
                ret.put("files", files);
                call.resolve(ret);
            } catch (Exception e) {
                call.reject("フォルダーの読み込みに失敗しました: " + e.getMessage(), e);
            }
        }).start();
    }

    private void collectFiles(
            ContentResolver resolver,
            DocumentFile dir,
            String prefix,
            JSArray out,
            int[] count
    ) {
        DocumentFile[] children = dir.listFiles();
        for (DocumentFile child : children) {
            if (count[0] >= MAX_FILES) {
                return;
            }
            String name = child.getName();
            if (name == null || name.isEmpty()) {
                continue;
            }
            if (child.isDirectory()) {
                if (SKIP_DIRS.contains(name)) {
                    continue;
                }
                String nextPrefix = prefix.isEmpty() ? name : prefix + "/" + name;
                collectFiles(resolver, child, nextPrefix, out, count);
            } else if (child.isFile()) {
                if (child.length() > MAX_FILE_BYTES) {
                    continue;
                }
                String relPath = prefix.isEmpty() ? name : prefix + "/" + name;
                try {
                    byte[] bytes = readAllBytes(resolver, child.getUri());
                    if (bytes == null) {
                        continue;
                    }
                    boolean binary = isBinaryExtension(name);
                    JSObject item = new JSObject();
                    item.put("path", relPath);
                    if (binary) {
                        item.put("encoding", "base64");
                        item.put("content", Base64.encodeToString(bytes, Base64.NO_WRAP));
                    } else {
                        item.put("encoding", "utf8");
                        item.put("content", new String(bytes, StandardCharsets.UTF_8));
                    }
                    out.put(item);
                    count[0]++;
                } catch (IOException ignored) {
                    // Skip unreadable file
                }
            }
        }
    }

    private boolean isBinaryExtension(String name) {
        int dot = name.lastIndexOf('.');
        if (dot < 0 || dot == name.length() - 1) {
            return false;
        }
        String ext = name.substring(dot + 1).toLowerCase(Locale.ROOT);
        return BINARY_EXTS.contains(ext);
    }

    private byte[] readAllBytes(ContentResolver resolver, Uri uri) throws IOException {
        try (InputStream is = resolver.openInputStream(uri)) {
            if (is == null) {
                return null;
            }
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            byte[] chunk = new byte[16384];
            int total = 0;
            int read;
            while ((read = is.read(chunk)) != -1) {
                total += read;
                if (total > MAX_FILE_BYTES) {
                    return null;
                }
                buffer.write(chunk, 0, read);
            }
            return buffer.toByteArray();
        }
    }
}

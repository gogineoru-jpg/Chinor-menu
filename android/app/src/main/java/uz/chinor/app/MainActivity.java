package uz.chinor.app;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Base64;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.util.UUID;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.util.Locale;

/**
 * Приложение Chinor: открывает рабочую программу кафе на весь экран.
 * Звук без нажатия, экран не гаснет, фото для меню можно выбрать из галереи,
 * голосовые уведомления идут через синтез речи Android.
 */
public class MainActivity extends Activity {

    static final String HOME = "https://chinor-menu.onrender.com/";
    static final String HOST = "chinor-menu.onrender.com";
    static final int FILE_REQ = 7;

    WebView web;
    ValueCallback<Uri[]> fileCallback;
    TextToSpeech tts;
    boolean ttsReady = false;
    boolean showingError = false;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setAllowFileAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " ChinorApp/1.0");

        web.addJavascriptInterface(new Bridge(), "ChinorNative");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (HOST.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (url != null && url.startsWith("https://")) showingError = false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline();
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                try {
                    Intent i = params.createIntent();
                    i.addCategory(Intent.CATEGORY_OPENABLE);
                    startActivityForResult(Intent.createChooser(i, "Фото"), FILE_REQ);
                } catch (Exception e) {
                    fileCallback = null;
                    return false;
                }
                return true;
            }
        });

        tts = new TextToSpeech(this, status -> {
            if (status == TextToSpeech.SUCCESS) {
                ttsReady = true;
                tts.setLanguage(new Locale("ru", "RU"));
            }
        });

        // когда интернет вернулся — перезагрузить страницу
        try {
            ConnectivityManager cm = getSystemService(ConnectivityManager.class);
            cm.registerDefaultNetworkCallback(new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network n) {
                    runOnUiThread(() -> { if (showingError) web.loadUrl(HOME); });
                }
            });
        } catch (Exception ignored) { }

        if (state != null) web.restoreState(state);
        else web.loadUrl(HOME);
    }

    void showOffline() {
        showingError = true;
        String html = "<html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                + "<body style='margin:0;font-family:sans-serif;background:#3a8a1c;color:#fff;display:flex;align-items:center;justify-content:center;height:100vh;text-align:center'>"
                + "<div style='padding:24px'><h2>Нет связи с сервером</h2><p>Internet yo'q. Проверьте интернет.</p>"
                + "<button onclick=\"location.href='" + HOME + "'\" style='height:56px;padding:0 28px;border:0;border-radius:14px;background:#f5a623;font-size:18px;font-weight:bold'>Повторить / Qayta</button></div></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
    }

    class Bridge {
        @JavascriptInterface
        public void speak(String text, String lang) {
            if (!ttsReady || text == null) return;
            runOnUiThread(() -> {
                Locale loc = (lang != null && lang.startsWith("uz")) ? new Locale("uz", "UZ") : new Locale("ru", "RU");
                int r = tts.setLanguage(loc);
                if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) tts.setLanguage(new Locale("ru", "RU"));
                tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "chinor");
            });
        }

        /** Список сопряжённых Bluetooth-устройств: JSON [{name,address}], либо "PERM" / "OFF" / "NONE". */
        @JavascriptInterface
        public String printers() {
            if (Build.VERSION.SDK_INT >= 31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT}, 11));
                return "PERM";
            }
            BluetoothAdapter a = BluetoothAdapter.getDefaultAdapter();
            if (a == null) return "NONE";
            if (!a.isEnabled()) return "OFF";
            try {
                JSONArray arr = new JSONArray();
                for (BluetoothDevice d : a.getBondedDevices()) {
                    JSONObject o = new JSONObject();
                    o.put("name", d.getName() == null ? d.getAddress() : d.getName());
                    o.put("address", d.getAddress());
                    arr.put(o);
                }
                return arr.toString();
            } catch (Exception e) {
                return "[]";
            }
        }

        /** Печать: address — MAC принтера, b64 — команды ESC/POS в base64. Ответ придёт в window.onChinorPrint(ok, msg). */
        @JavascriptInterface
        public void printRaw(String address, String b64) {
            new Thread(() -> {
                String err = null;
                BluetoothSocket sock = null;
                try {
                    byte[] data = Base64.decode(b64, Base64.DEFAULT);
                    BluetoothAdapter a = BluetoothAdapter.getDefaultAdapter();
                    if (a == null || !a.isEnabled()) throw new Exception("Bluetooth выключен");
                    BluetoothDevice dev = a.getRemoteDevice(address);
                    UUID spp = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
                    try {
                        sock = dev.createRfcommSocketToServiceRecord(spp);
                        sock.connect();
                    } catch (Exception e1) {
                        try { if (sock != null) sock.close(); } catch (Exception ignored) { }
                        try {
                            sock = dev.createInsecureRfcommSocketToServiceRecord(spp);
                            sock.connect();
                        } catch (Exception e2) {
                            try { if (sock != null) sock.close(); } catch (Exception ignored) { }
                            Method m = dev.getClass().getMethod("createRfcommSocket", int.class);
                            sock = (BluetoothSocket) m.invoke(dev, 1);
                            sock.connect();
                        }
                    }
                    OutputStream out = sock.getOutputStream();
                    for (int i = 0; i < data.length; i += 1024) {
                        out.write(data, i, Math.min(1024, data.length - i));
                        out.flush();
                        Thread.sleep(35);
                    }
                    Thread.sleep(600);
                } catch (Exception e) {
                    err = e.getMessage() == null ? e.toString() : e.getMessage();
                } finally {
                    try { if (sock != null) sock.close(); } catch (Exception ignored) { }
                }
                final String msg = err == null ? "" : err.replace("'", " ").replace("\\", " ").replace("\n", " ").replace("\r", " ");
                final boolean ok = err == null;
                runOnUiThread(() -> web.evaluateJavascript("window.onChinorPrint&&window.onChinorPrint(" + ok + ",'" + msg + "')", null));
            }).start();
        }

        @JavascriptInterface
        public boolean hasLang(String lang) {
            if (!ttsReady) return false;
            int r = tts.isLanguageAvailable(new Locale(lang));
            return r >= TextToSpeech.LANG_AVAILABLE;
        }
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req == FILE_REQ && fileCallback != null) {
            Uri[] result = null;
            if (res == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    result = new Uri[n];
                    for (int i = 0; i < n; i++) result[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    result = new Uri[]{data.getData()};
                }
            }
            fileCallback.onReceiveValue(result);
            fileCallback = null;
            return;
        }
        super.onActivityResult(req, res, data);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack() && !showingError) web.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
    }

    @Override
    protected void onDestroy() {
        if (tts != null) tts.shutdown();
        web.destroy();
        super.onDestroy();
    }
}

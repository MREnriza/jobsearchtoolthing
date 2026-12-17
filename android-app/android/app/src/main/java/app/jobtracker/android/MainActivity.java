package app.jobtracker.android;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // Register before super.onCreate() creates the bridge so the
        // Downloader plugin is available to the web UI at page load.
        registerPlugin(DownloaderPlugin.class);
        super.onCreate(savedInstanceState);
    }
}

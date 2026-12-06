package org.sumuww.wallet

import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.junit.Test

class PqSeedWalletTest {
    @Test fun restoreAndSignWithReleaseRuntime() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val app = instrumentation.targetContext
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val builtins = Python.getInstance().getModule("builtins")
        val scope = builtins.callAttr("dict")
        scope.callAttr("__setitem__", "cache", app.cacheDir.absolutePath)
        val fixture = instrumentation.context.assets.open("pq_wallet_interop.py").bufferedReader().use { it.readText() }
        builtins.callAttr("exec", fixture, scope)
        builtins.callAttr("exec", """
            import wallet_runtime
            keystore._publish_no_replace = wallet_runtime._publish_android
            check(cache)
        """.trimIndent(), scope)
    }
}

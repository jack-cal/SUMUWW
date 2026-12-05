package org.sumuww.miner

import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class PqIntegrationTest {
 @Test fun nodeWalletExchangeAndRecovery() {
  val context=InstrumentationRegistry.getInstrumentation().targetContext
  if(!Python.isStarted())Python.start(AndroidPlatform(context))
  val selection=InstrumentationRegistry.getArguments().getString("pq_suite","all")
  val result=JSONObject(Python.getInstance().getModule("android_selftest").callAttr("run_json",selection).toString())
  File(context.getExternalFilesDir(null),"pq-integration-test.json").writeText(result.toString(2))
  val status=android.os.Bundle()
  status.putString("pq_summary",JSONObject().put("tests",result.getInt("tests")).put("passed",result.getBoolean("passed")).put("backend",result.getString("backend")).toString())
  InstrumentationRegistry.getInstrumentation().sendStatus(0,status)
  assertEquals("native",result.getString("backend"))
  assertTrue(result.toString(),result.getBoolean("passed"))
 }
}

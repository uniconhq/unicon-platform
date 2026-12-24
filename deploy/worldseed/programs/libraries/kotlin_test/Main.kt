import org.junit.platform.engine.discovery.DiscoverySelectors.selectClass
import org.junit.platform.launcher.core.LauncherDiscoveryRequestBuilder
import org.junit.platform.launcher.core.LauncherFactory
import org.junit.platform.launcher.listeners.SummaryGeneratingListener

fun main() {
    val heard = SummaryGeneratingListener()
    val asked = LauncherDiscoveryRequestBuilder.request().selectors(selectClass(SquareTest::class.java)).build()
    LauncherFactory.create().execute(asked, heard)
    println("${heard.summary.testsSucceededCount} passed ${heard.summary.testsFailedCount} failed")
}

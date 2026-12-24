import static org.junit.platform.engine.discovery.DiscoverySelectors.selectClass;

import org.junit.platform.launcher.core.*;
import org.junit.platform.launcher.listeners.SummaryGeneratingListener;

public class Main {
    public static void main(String[] args) {
        var heard = new SummaryGeneratingListener();
        var asked = LauncherDiscoveryRequestBuilder.request().selectors(selectClass(SquareTest.class)).build();
        LauncherFactory.create().execute(asked, heard);
        System.out.println(heard.getSummary().getTestsSucceededCount() + " passed " + heard.getSummary().getTestsFailedCount() + " failed");
    }
}

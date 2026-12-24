// Run against the user's Mojang 26.2 client.jar and its JOML library.
// javac -cp client.jar:joml.jar JavaRenderOracle.java
// java -cp .:client.jar:joml.jar JavaRenderOracle
import com.mojang.blaze3d.vertex.PoseStack;
import net.minecraft.client.resources.model.cuboid.ItemTransform;
import org.joml.Vector3f;
import org.joml.Matrix4f;
import java.util.Locale;

/** Sample the real Java ItemTransform, without booting Minecraft or an OpenGL client. */
public final class JavaRenderOracle {
    public static void main(String[] args) {
        ItemTransform transform = new ItemTransform(
            new Vector3f(23, -47, 81), new Vector3f(1.25f / 16, -2.5f / 16, 3.75f / 16),
            new Vector3f(2, .5f, 1.25f));
        System.out.println("[");
        for (int hand = 0; hand < 2; hand++) {
            PoseStack stack = new PoseStack();
            transform.apply(hand == 1, stack.last());
            if (args.length > 0 && args[0].equals("flip")) {
                // LayerRenderState applies modern localTransform after ItemTransform.
                stack.last().mulPose(new Matrix4f().scaling(1, -1, -1));
            }
            Vector3f point = stack.last().pose().transformPosition(new Vector3f(.75f, 1.6875f, .46875f));
            System.out.printf(Locale.ROOT,
                "  {\"left\":%s,\"point\":[%.9f,%.9f,%.9f]}%s%n",
                hand == 1, point.x() * 16, point.y() * 16, point.z() * 16, hand == 0 ? "," : "");
        }
        System.out.println("]");
    }
}

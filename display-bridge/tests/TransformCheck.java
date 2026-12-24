import org.j2b.display.ItemDisplayMath;

class TransformCheck {
    private static void check(double got, double expected) {
        if (!(Math.abs(got - expected) < 1e-5)) throw new AssertionError(got + " != " + expected);
    }

    public static void main(String[] args) {
        check(ItemDisplayMath.effectiveScale(0, 0, 0), 0.0625);
        check(ItemDisplayMath.effectiveScale(-1, 2, 3), 2);
        check(ItemDisplayMath.effectiveScale(20, 20, 20), 16);
        check(ItemDisplayMath.bedrockYaw(90), -90);
        for (float scale : new float[]{0.5f, 1, 2}) {
            double[] p = ItemDisplayMath.adjustedPosition(10, 64, 5, 1, 0.5f, 0, 90, 0, scale);
            check(p[0], 10);
            check(p[1] + 23.0 / 16 * scale, 64.5);
            check(p[2], 6);
        }
        float[] pose = ItemDisplayMath.computeHeadPose(0, 0, 0, 0, 1, 0, 0, 0, 1);
        for (float angle : pose) check(angle, 0);
    }
}

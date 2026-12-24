package org.j2b.display;

/**
 * Pure 3D transform math translating Java {@code minecraft:item_display} transforms into
 * Bedrock {@code minecraft:armor_stand} head-slot pose, position, yaw, and uniform scale.
 *
 * <p>Head bone pivot of GeyserIntegratedPack's adult armor stand is at Y = 23/16 = 1.4375 blocks.
 * Placed item-display attachables bind to {@code head} with center at [0, 23, 0] (pivot [0, 8, 0],
 * position [0, 15, 0]), so positioning the armor stand at
 * {@code origin + rotated(translation) - (0, 1.4375 * scale, 0)} aligns the item center to the
 * exact Java ItemDisplay origin for any uniform scale.
 */
public final class ItemDisplayMath {
    public static final float ADULT_HEAD_PIVOT_BLOCKS = 23.0f / 16.0f; // 1.4375f
    // Matches GeyserAttributeType.SCALE [0.0625, 16.0] so pivot offset always matches Bedrock SCALE.
    public static final float MIN_BEDROCK_SCALE = 0.0625f;
    public static final float MAX_BEDROCK_SCALE = 16.0f;

    private ItemDisplayMath() {
    }

    /**
     * Computes uniform Bedrock scale from Java ItemDisplay 3-axis scale vector, clamped to Geyser's
     * {@code minecraft:scale} attribute bounds so head-pivot offset stays exact.
     */
    public static float effectiveScale(float sx, float sy, float sz) {
        float avg = (Math.abs(sx) + Math.abs(sy) + Math.abs(sz)) / 3.0f;
        if (avg < MIN_BEDROCK_SCALE) {
            return MIN_BEDROCK_SCALE;
        }
        return Math.min(avg, MAX_BEDROCK_SCALE);
    }

    /**
     * Java ItemDisplay faces opposite to Java/Bedrock ArmorStand; add 180 degrees.
     */
    public static float bedrockYaw(float javaYaw) {
        return wrapDegrees(javaYaw + 180.0f);
    }

    /**
     * Wraps an angle in degrees to {@code [-180, 180)}.
     */
    public static float wrapDegrees(float deg) {
        float wrapped = deg % 360.0f;
        if (wrapped >= 180.0f) {
            wrapped -= 360.0f;
        }
        if (wrapped < -180.0f) {
            wrapped += 360.0f;
        }
        return wrapped;
    }

    /**
     * Applies Java DisplayRenderer entity orientation {@code R_y(-yaw) * R_x(pitch) * t}.
     */
    public static double[] rotateTranslation(float tx, float ty, float tz, float yawDeg, float pitchDeg) {
        if (tx == 0.0f && ty == 0.0f && tz == 0.0f) {
            return new double[] {0.0, 0.0, 0.0};
        }
        double pr = Math.toRadians(pitchDeg);
        double cp = Math.cos(pr);
        double sp = Math.sin(pr);
        double x1 = tx;
        double y1 = ty * cp - tz * sp;
        double z1 = ty * sp + tz * cp;

        double yr = Math.toRadians(-yawDeg);
        double cy = Math.cos(yr);
        double sy = Math.sin(yr);
        double x2 = x1 * cy + z1 * sy;
        double y2 = y1;
        double z2 = -x1 * sy + z1 * cy;
        return new double[] {x2, y2, z2};
    }

    /**
     * Computes Java ArmorStand feet position so its scaled head pivot sits on the exact Java
     * ItemDisplay translated origin.
     */
    public static double[] adjustedPosition(
            double originX, double originY, double originZ,
            float tx, float ty, float tz,
            float yawDeg, float pitchDeg,
            float effectiveScale
    ) {
        double[] rotated = rotateTranslation(tx, ty, tz, yawDeg, pitchDeg);
        double headPivotY = (double) ADULT_HEAD_PIVOT_BLOCKS * (double) effectiveScale;
        return new double[] {
                originX + rotated[0],
                originY + rotated[1] - headPivotY,
                originZ + rotated[2]
        };
    }

    /**
     * Computes Java ArmorStand {@code DATA_HEAD_POSE} Euler angles {@code (hx, hy, hz)} in degrees.
     *
     * <p>Unpatched Geyser {@code ArmorStandEntity.setHeadRotation()} encodes these exact angles via
     * {@code MARK_VARIANT + BRIBED/INTERESTED/CHARGED/POWERED}, matching our former Geyser-patched
     * {@code ItemDisplayEntity.applyHeadPose()} bit-for-bit.
     */
    public static float[] computeHeadPose(
            float pitchDeg,
            float lx, float ly, float lz, float lw,
            float rx, float ry, float rz, float rw
    ) {
        // Java DisplayRenderer applies: R_y(-yaw) * R_x(pitch) * leftRot * rightRot * R_y(180).
        // ArmorStand with yaw = javaYaw + 180 already applies R_y(180 - yaw).
        // Remaining local rotation in head frame: M = R_y(180) * R_x(pitch) * leftRot * rightRot * R_y(180).
        double[][] m = rotX(Math.toRadians(pitchDeg));

        if (!isIdentityQuaternion(lx, ly, lz, lw)) {
            m = mul3(m, quatToMat(lx, ly, lz, lw));
        }
        if (!isIdentityQuaternion(rx, ry, rz, rw)) {
            m = mul3(m, quatToMat(rx, ry, rz, rw));
        }

        // Conjugate by R_y(180) = diag(-1, 1, -1): flips signs of [0][1], [1][0], [1][2], [2][1].
        m[0][1] = -m[0][1];
        m[1][0] = -m[1][0];
        m[1][2] = -m[1][2];
        m[2][1] = -m[2][1];

        // Decompose M = R_z(-hz) * R_y(-hy) * R_x(+hx) (Java/Bedrock ArmorStand headPose convention).
        double sinB = Math.max(-1.0, Math.min(1.0, -m[2][0]));
        double b = Math.asin(sinB);
        double a;
        double c;
        if (Math.abs(Math.cos(b)) > 1e-5) {
            c = Math.atan2(m[2][1], m[2][2]);
            a = Math.atan2(m[1][0], m[0][0]);
        } else {
            c = Math.atan2(-m[1][2], m[1][1]);
            a = 0.0;
        }

        float hx = (float) Math.toDegrees(c);
        float hy = (float) Math.toDegrees(-b);
        float hz = (float) Math.toDegrees(-a);
        return new float[] {hx, hy, hz};
    }

    public static boolean isIdentityQuaternion(float x, float y, float z, float w) {
        return Math.abs(x) < 1e-6f
                && Math.abs(y) < 1e-6f
                && Math.abs(z) < 1e-6f
                && Math.abs(Math.abs(w) - 1.0f) < 1e-6f;
    }

    private static double[][] rotX(double rad) {
        double c = Math.cos(rad);
        double s = Math.sin(rad);
        return new double[][] {
                {1.0, 0.0, 0.0},
                {0.0, c, -s},
                {0.0, s, c}
        };
    }

    private static double[][] quatToMat(float x, float y, float z, float w) {
        double dx = x, dy = y, dz = z, dw = w;
        double xx = dx * dx, yy = dy * dy, zz = dz * dz;
        double xy = dx * dy, xz = dx * dz, yz = dy * dz;
        double wx = dw * dx, wy = dw * dy, wz = dw * dz;
        return new double[][] {
                {1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)},
                {2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)},
                {2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)}
        };
    }

    private static double[][] mul3(double[][] a, double[][] b) {
        double[][] out = new double[3][3];
        for (int i = 0; i < 3; i++) {
            for (int j = 0; j < 3; j++) {
                out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j];
            }
        }
        return out;
    }
}

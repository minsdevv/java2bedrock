package org.j2b.extension;

import org.cloudburstmc.math.vector.Vector3f;
import org.geysermc.event.PostOrder;
import org.geysermc.event.subscribe.Subscribe;
import org.geysermc.geyser.api.connection.GeyserConnection;
import org.geysermc.geyser.api.entity.custom.CustomEntityDefinition;
import org.geysermc.geyser.api.entity.data.GeyserEntityDataTypes;
import org.geysermc.geyser.api.entity.property.type.GeyserStringEnumProperty;
import org.geysermc.geyser.api.event.bedrock.SessionDisconnectEvent;
import org.geysermc.geyser.api.event.java.ServerSpawnEntityEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserDefineEntitiesEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserDefineEntityPropertiesEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserDefineResourcePacksEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserPostInitializeEvent;
import org.geysermc.geyser.api.event.lifecycle.GeyserPreInitializeEvent;
import org.geysermc.geyser.api.extension.Extension;
import org.geysermc.geyser.api.pack.PackCodec;
import org.geysermc.geyser.api.pack.ResourcePack;
import org.geysermc.geyser.api.pack.UrlPackCodec;
import org.geysermc.geyser.api.pack.option.ResourcePackOption;
import org.geysermc.geyser.api.util.Identifier;

import java.io.IOException;
import java.io.OutputStream;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.SeekableByteChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * Geyser 2.11+ Companion Extension (Scaffolding-style) for Java2Bedrock Universal Converter.
 *
 * <p>Responsibilities:
 * <ul>
 *   <li>Reads {@code furniture_registry.json} and {@code mob_registry.json}
 *       from the extension data folder (or {@code ../custom_mappings/} fallback).</li>
 *   <li>Registers custom Bedrock entities via {@link GeyserDefineEntitiesEvent}.</li>
 *   <li>Registers Molang animation state properties ({@code j2b:anim_state}) via {@link GeyserDefineEntityPropertiesEvent}.</li>
 *   <li>Intercepts Java {@code minecraft:item_display} and ModelEngine carrier spawns via
 *       {@link ServerSpawnEntityEvent} and applies custom entity definitions, hitboxes, scales, seat offsets,
 *       and initial Molang animation states.</li>
 * </ul>
 */
public class J2BCompanionExtension implements Extension {

    private static final Identifier ITEM_DISPLAY_ID = Identifier.of("minecraft", "item_display");
    private static final Identifier ANIM_PROP_ID = Identifier.of("j2b", "anim_state");

    public static final class FurnitureSpec {
        public final String bedrockId;
        public final float width;
        public final float height;
        public final Float seatHeight;
        public final Integer customModelData;
        public CustomEntityDefinition definition;

        public FurnitureSpec(String bedrockId, float width, float height, Float seatHeight, Integer customModelData) {
            this.bedrockId = bedrockId;
            this.width = width;
            this.height = height;
            this.seatHeight = seatHeight;
            this.customModelData = customModelData;
        }
    }

    public static final class MobSpec {
        public final String bedrockId;
        public final List<String> animationStates;
        public final String defaultState;
        public CustomEntityDefinition definition;
        public GeyserStringEnumProperty animProperty;

        public MobSpec(String bedrockId, List<String> animationStates, String defaultState) {
            this.bedrockId = bedrockId;
            this.animationStates = animationStates;
            this.defaultState = defaultState;
        }
    }

    private final Map<String, FurnitureSpec> furnitureByBedrockId = new LinkedHashMap<>();
    private final Map<String, MobSpec> mobsByBedrockId = new LinkedHashMap<>();
    private boolean registriesLoaded = false;
    private boolean warnedMultiFurnitureAmbiguity = false;

    private Path resolveRegistryFile(Path dataFolder, String fileName) {
        Path direct = dataFolder.resolve(fileName);
        if (Files.isRegularFile(direct)) {
            return direct;
        }
        Path parentMappings = dataFolder.toAbsolutePath().getParent() != null
            && dataFolder.toAbsolutePath().getParent().getParent() != null
            ? dataFolder.toAbsolutePath().getParent().getParent().resolve("custom_mappings").resolve(fileName)
            : null;
        if (parentMappings != null && Files.isRegularFile(parentMappings)) {
            return parentMappings;
        }
        return direct;
    }

    private synchronized void ensureRegistriesLoaded() {
        if (this.registriesLoaded) {
            return;
        }
        this.registriesLoaded = true;
        Path folder = this.dataFolder();
        try {
            Files.createDirectories(folder);
        } catch (IOException ignored) {
        }
        loadFurnitureRegistry(resolveRegistryFile(folder, "furniture_registry.json"));
        loadMobRegistry(resolveRegistryFile(folder, "mob_registry.json"));
    }

    private void loadFurnitureRegistry(Path file) {
        if (!Files.isRegularFile(file)) {
            return;
        }
        try {
            String raw = Files.readString(file, StandardCharsets.UTF_8);
            Pattern entryPat = Pattern.compile(
                "\"bedrock_entity_identifier\"\\s*:\\s*\"([^\"]+)\"[\\s\\S]*?"
                + "\"custom_model_data\"\\s*:\\s*(null|-?[0-9]+)[\\s\\S]*?"
                + "\"width\"\\s*:\\s*([0-9.]+)[\\s\\S]*?"
                + "\"height\"\\s*:\\s*([0-9.]+)[\\s\\S]*?"
                + "\"seat_height\"\\s*:\\s*(null|-?[0-9.]+)"
            );
            Matcher m = entryPat.matcher(raw);
            while (m.find()) {
                String id = m.group(1);
                Integer cmd = "null".equals(m.group(2)) ? null : Integer.valueOf(m.group(2));
                float w = Float.parseFloat(m.group(3));
                float h = Float.parseFloat(m.group(4));
                Float seat = "null".equals(m.group(5)) ? null : Float.valueOf(m.group(5));
                FurnitureSpec spec = new FurnitureSpec(id, w, h, seat, cmd);
                this.furnitureByBedrockId.put(id, spec);
            }
        } catch (Exception ex) {
            this.logger().warning("Failed to parse furniture_registry.json: " + ex.getMessage());
        }
    }

    private void loadMobRegistry(Path file) {
        if (!Files.isRegularFile(file)) {
            return;
        }
        try {
            String raw = Files.readString(file, StandardCharsets.UTF_8);
            Pattern entryPat = Pattern.compile(
                "\"bedrock_entity_identifier\"\\s*:\\s*\"([^\"]+)\"[\\s\\S]*?"
                + "\"animation_states\"\\s*:\\s*\\[([^\\]]*)\\][\\s\\S]*?"
                + "\"default_animation_state\"\\s*:\\s*\"([^\"]+)\""
            );
            Matcher m = entryPat.matcher(raw);
            while (m.find()) {
                String id = m.group(1);
                String statesRaw = m.group(2);
                String defState = m.group(3);
                List<String> states = new ArrayList<>();
                Matcher sm = Pattern.compile("\"([^\"]+)\"").matcher(statesRaw);
                while (sm.find()) {
                    states.add(sm.group(1));
                }
                if (states.isEmpty()) {
                    states = Collections.singletonList("idle");
                }
                MobSpec spec = new MobSpec(id, states, defState);
                this.mobsByBedrockId.put(id, spec);
            }
        } catch (Exception ex) {
            this.logger().warning("Failed to parse mob_registry.json: " + ex.getMessage());
        }
    }

    @Subscribe
    public void onDefineEntityProperties(GeyserDefineEntityPropertiesEvent event) {
        ensureRegistriesLoaded();
        for (MobSpec mob : this.mobsByBedrockId.values()) {
            Identifier entityId = Identifier.of(mob.bedrockId);
            mob.animProperty = event.registerEnumProperty(
                entityId,
                ANIM_PROP_ID,
                mob.animationStates,
                mob.defaultState
            );
        }
    }

    @Subscribe
    public void onDefineEntities(GeyserDefineEntitiesEvent event) {
        ensureRegistriesLoaded();
        for (FurnitureSpec furn : this.furnitureByBedrockId.values()) {
            CustomEntityDefinition def = CustomEntityDefinition.of(Identifier.of(furn.bedrockId));
            furn.definition = def;
            event.register(def);
        }
        for (MobSpec mob : this.mobsByBedrockId.values()) {
            CustomEntityDefinition def = CustomEntityDefinition.of(Identifier.of(mob.bedrockId));
            mob.definition = def;
            event.register(def);
        }
        this.logger().info(
            "J2BCompanion registered " + this.furnitureByBedrockId.size() + " furniture entities and "
            + this.mobsByBedrockId.size() + " custom mob entities."
        );
    }

    @Subscribe
    public void onServerSpawnEntity(ServerSpawnEntityEvent event) {
        if (event.entityType() == null) {
            return;
        }
        if (event.entityType().is(ITEM_DISPLAY_ID) && !this.furnitureByBedrockId.isEmpty()) {
            if (this.furnitureByBedrockId.size() > 1) {
                if (!this.warnedMultiFurnitureAmbiguity) {
                    this.logger().warning(
                        "Multiple furniture entries registered (" + this.furnitureByBedrockId.size()
                        + "); skipping ambiguous ItemDisplay override so non-matching displays keep native rendering."
                    );
                    this.warnedMultiFurnitureAmbiguity = true;
                }
                return;
            }
            FurnitureSpec singleFurn = this.furnitureByBedrockId.values().iterator().next();
            if (singleFurn.definition != null) {
                event.definition(singleFurn.definition);
                event.preSpawnConsumer(entity -> {
                    entity.override(GeyserEntityDataTypes.WIDTH, singleFurn.width);
                    entity.override(GeyserEntityDataTypes.HEIGHT, singleFurn.height);
                    entity.override(GeyserEntityDataTypes.SCALE, 1.0f);
                    if (singleFurn.seatHeight != null) {
                        entity.override(
                            GeyserEntityDataTypes.SEAT_OFFSET,
                            Vector3f.from(0.0f, singleFurn.seatHeight, 0.0f)
                        );
                        entity.override(GeyserEntityDataTypes.SEAT_HAS_ROTATION, true);
                    }
                });
            }
        }
    }

    @Subscribe(postOrder = PostOrder.LAST)
    public void onDefineResourcePacks(GeyserDefineResourcePacksEvent event) {
        CdnPackConfig cdn = loadCdnPackConfig();
        if (cdn == null || !cdn.enabled) {
            return;
        }
        try {
            Files.createDirectories(cdn.publishDir);
        } catch (IOException ex) {
            this.logger().warning("CDN pack bridge could not create publish_dir " + cdn.publishDir + ": " + ex.getMessage());
            return;
        }

        List<ResourcePack> snapshot = new ArrayList<>(event.resourcePacks());
        int converted = 0;
        for (ResourcePack pack : snapshot) {
            if (pack == null || pack.codec() instanceof UrlPackCodec) {
                continue;
            }
            try {
                UUID uuid = pack.uuid();
                String rawName = pack.manifest() != null && pack.manifest().header() != null
                    ? pack.manifest().header().name()
                    : uuid.toString().substring(0, 8);
                String slug = sanitizeSlug(rawName, uuid);

                Path tmpFile = cdn.publishDir.resolve(".be-" + slug + "-" + uuid.toString().substring(0, 8) + ".tmp");
                String sha256Hex = copyPackAndHash(pack.codec(), tmpFile);
                String shortHash = sha256Hex.substring(0, 12);
                String fileName = "be-" + slug + "-" + shortHash + ".zip";
                Path published = cdn.publishDir.resolve(fileName).normalize();
                if (!published.startsWith(cdn.publishDir)) {
                    Files.deleteIfExists(tmpFile);
                    continue;
                }
                if (!Files.isRegularFile(published) || Files.size(published) != Files.size(tmpFile)) {
                    try {
                        Files.move(tmpFile, published, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                    } catch (IOException ignored) {
                        Files.move(tmpFile, published, StandardCopyOption.REPLACE_EXISTING);
                    }
                } else {
                    Files.deleteIfExists(tmpFile);
                }
                cleanupOldRevisions(cdn.publishDir, "be-" + slug + "-", published);

                String publicUrl = cdn.publicBaseUrl + "/" + fileName;
                PackCodec urlCodec = buildLocalBackedUrlCodec(publicUrl, published);
                ResourcePack cdnPack = ResourcePack.create(urlCodec);

                Collection<ResourcePackOption<?>> existingOptions = event.options(uuid);
                ResourcePackOption<?>[] optArray = existingOptions != null && !existingOptions.isEmpty()
                    ? existingOptions.toArray(new ResourcePackOption<?>[0])
                    : new ResourcePackOption<?>[0];

                event.unregister(uuid);
                event.register(cdnPack, optArray);
                converted++;
                this.logger().info(
                    "CDN bridged pack '" + rawName + "' (" + Files.size(published) + " B) -> " + publicUrl
                );
            } catch (Throwable t) {
                this.logger().warning("Failed to CDN-bridge pack " + pack.uuid() + ": " + t.getMessage());
            }
        }
        if (converted > 0) {
            this.logger().info(
                "CDN pack bridge converted " + converted + " local pack(s) to UrlPackCodec (" + cdn.publicBaseUrl + ")."
            );
        }
    }

    private static final class CdnPackConfig {
        final boolean enabled;
        final Path publishDir;
        final String publicBaseUrl;

        CdnPackConfig(boolean enabled, Path publishDir, String publicBaseUrl) {
            this.enabled = enabled;
            this.publishDir = publishDir;
            this.publicBaseUrl = publicBaseUrl;
        }
    }

    private CdnPackConfig loadCdnPackConfig() {
        Path cfg = this.dataFolder().resolve("cdn_packs.json");
        if (!Files.isRegularFile(cfg)) {
            return null;
        }
        try {
            String raw = Files.readString(cfg, StandardCharsets.UTF_8);
            Matcher enM = Pattern.compile("\"enabled\"\\s*:\\s*(true|false)").matcher(raw);
            boolean enabled = enM.find() && "true".equals(enM.group(1));
            if (!enabled) {
                return null;
            }
            Matcher dirM = Pattern.compile("\"publish_dir\"\\s*:\\s*\"([^\"]+)\"").matcher(raw);
            Matcher urlM = Pattern.compile("\"public_base_url\"\\s*:\\s*\"([^\"]+)\"").matcher(raw);
            if (!dirM.find() || !urlM.find()) {
                return null;
            }
            Path dir = Path.of(dirM.group(1));
            if (!dir.isAbsolute()) {
                dir = this.dataFolder().toAbsolutePath().resolve(dir).normalize();
            }
            String baseUrl = urlM.group(1).trim();
            while (baseUrl.endsWith("/")) {
                baseUrl = baseUrl.substring(0, baseUrl.length() - 1);
            }
            if (baseUrl.isEmpty()) {
                return null;
            }
            return new CdnPackConfig(true, dir, baseUrl);
        } catch (Exception ex) {
            this.logger().warning("Failed to parse cdn_packs.json: " + ex.getMessage());
            return null;
        }
    }

    private static PackCodec buildLocalBackedUrlCodec(String publicUrl, Path localZip) {
        PackCodec urlCodec = PackCodec.url(publicUrl);
        try {
            PackCodec localCodec = PackCodec.path(localZip);
            Field fallbackField = urlCodec.getClass().getDeclaredField("fallback");
            fallbackField.setAccessible(true);
            fallbackField.set(urlCodec, localCodec);
        } catch (Throwable ignored) {
            // Gracefully falls back to standard Geyser UrlPackCodec HTTP download if internal field ever changes.
        }
        return urlCodec;
    }

    private static String copyPackAndHash(PackCodec codec, Path dest) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] buf = new byte[64 * 1024];
        ByteBuffer bb = ByteBuffer.wrap(buf);
        try (SeekableByteChannel ch = codec.serialize(); OutputStream out = Files.newOutputStream(dest)) {
            ch.position(0);
            int n;
            while ((n = ch.read(bb)) > 0) {
                out.write(buf, 0, n);
                md.update(buf, 0, n);
                bb.clear();
            }
        }
        byte[] digest = md.digest();
        StringBuilder sb = new StringBuilder(digest.length * 2);
        for (byte b : digest) {
            sb.append(Character.forDigit((b >>> 4) & 0xF, 16));
            sb.append(Character.forDigit(b & 0xF, 16));
        }
        return sb.toString();
    }

    private static String sanitizeSlug(String name, UUID uuid) {
        String s = name == null ? "" : name.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]+", "_");
        s = s.replaceAll("^_+|_+$", "");
        if (s.isEmpty()) {
            s = uuid.toString().substring(0, 8);
        }
        if (s.length() > 32) {
            s = s.substring(0, 32).replaceAll("_+$", "");
        }
        return s;
    }

    private static void cleanupOldRevisions(Path dir, String prefix, Path keepCurrent) {
        try (Stream<Path> stream = Files.list(dir)) {
            List<Path> matches = new ArrayList<>();
            stream.forEach(p -> {
                String fn = p.getFileName().toString();
                if (fn.startsWith(prefix) && fn.endsWith(".zip") && Files.isRegularFile(p)) {
                    matches.add(p);
                }
            });
            if (matches.size() <= 2) {
                return;
            }
            matches.sort(Comparator.comparingLong(J2BCompanionExtension::mtimeSafe).reversed());
            for (int i = 2; i < matches.size(); i++) {
                Path candidate = matches.get(i);
                if (!candidate.equals(keepCurrent)) {
                    Files.deleteIfExists(candidate);
                }
            }
        } catch (IOException ignored) {
        }
    }

    private static long mtimeSafe(Path p) {
        try {
            return Files.getLastModifiedTime(p).toMillis();
        } catch (IOException e) {
            return 0L;
        }
    }

    @Subscribe
    public void onPreInitialize(GeyserPreInitializeEvent event) {
        applySignalingPortOverride();
    }

    private void applySignalingPortOverride() {
        String existing = System.getProperty("geyserSignalingPort");
        if (existing != null && !existing.isBlank()) {
            return;
        }
        Path cfg = this.dataFolder().resolve("cdn_packs.json");
        if (!Files.isRegularFile(cfg)) {
            return;
        }
        try {
            String raw = Files.readString(cfg, StandardCharsets.UTF_8);
            Matcher m = Pattern.compile("\"signaling_port\"\\s*:\\s*([0-9]+)").matcher(raw);
            if (!m.find()) {
                return;
            }
            int port = Integer.parseInt(m.group(1));
            if (port >= 1 && port <= 65535) {
                System.setProperty("geyserSignalingPort", Integer.toString(port));
                this.logger().info(
                    "Set geyserSignalingPort=" + port
                    + " (RakNet stays on bedrock.port while NetherNet built-in signaling listens on TCP " + port + ")."
                );
            }
        } catch (Exception ex) {
            this.logger().warning("Failed to apply signaling_port override from cdn_packs.json: " + ex.getMessage());
        }
    }

    @Subscribe
    public void onSessionDisconnect(SessionDisconnectEvent event) {
        if (event == null || event.connection() == null) {
            return;
        }
        try {
            GeyserConnection conn = event.connection();
            Map<String, String> data = new LinkedHashMap<>();
            data.put("timestampMs", Long.toString(System.currentTimeMillis()));
            if (conn.javaUuid() != null) {
                data.put("uuid", conn.javaUuid().toString());
            }
            putNonEmpty(data, "xuid", conn.xuid());
            putNonEmpty(data, "bedrockName", conn.bedrockUsername());
            putNonEmpty(data, "javaName", conn.javaUsername());
            putNonEmpty(data, "reason", stripFormatting(event.disconnectReason()));
            putNonEmpty(data, "version", conn.version());
            data.put("protocol", Integer.toString(conn.protocolVersion()));
            if (conn.platform() != null) {
                data.put("deviceOs", conn.platform().toString());
            }
            data.put("ping", Integer.toString(conn.ping()));
            String joinHost = conn.joinAddress();
            if (joinHost != null && !joinHost.isEmpty()) {
                data.put("joinAddress", joinHost + ":" + conn.joinPort());
            }

            // Extract real IP, transport (RAKNET vs NETHERNET), and NetherNetConnectionStats safely via reflection
            extractTransportDiagnostics(conn, data);

            forwardDisconnectToMinsCore(data);
        } catch (Throwable ignored) {
            // Never disrupt Geyser disconnect lifecycle
        }
    }

    private static void extractTransportDiagnostics(GeyserConnection conn, Map<String, String> data) {
        String transport = "UNKNOWN";
        try {
            Method getSock = conn.getClass().getMethod("getSocketAddress");
            Object addrObj = getSock.invoke(conn);
            if (addrObj instanceof InetSocketAddress isa && isa.getAddress() != null) {
                data.put("ip", isa.getAddress().getHostAddress());
            }
        } catch (Throwable ignored) {
        }

        try {
            Object upstream = conn.getClass().getMethod("getUpstream").invoke(conn);
            if (upstream != null) {
                Object bs = upstream.getClass().getMethod("getSession").invoke(upstream);
                if (bs != null) {
                    Object peer = bs.getClass().getMethod("getPeer").invoke(bs);
                    if (peer != null) {
                        String peerCls = peer.getClass().getName();
                        Object channel = peer.getClass().getMethod("getChannel").invoke(peer);
                        String chCls = channel != null ? channel.getClass().getName() : "";

                        if (peerCls.contains("NetherNet") || chCls.contains("NetherNet")) {
                            transport = "NETHERNET";
                            if (channel != null) {
                                extractNetherNetStats(channel, data);
                            }
                        } else if (!chCls.isEmpty() || !peerCls.isEmpty()) {
                            transport = "RAKNET";
                        }
                    }
                }
            }
        } catch (Throwable ignored) {
        }
        data.put("transport", transport);
    }

    private static void extractNetherNetStats(Object channel, Map<String, String> data) {
        try {
            ClassLoader cl = channel.getClass().getClassLoader();
            Class<?> statsCls = Class.forName(
                "org.geysermc.geyser.network.bedrock.nethernet.NetherNetConnectionStats",
                false,
                cl
            );
            Class<?> nnChanCls = Class.forName(
                "org.cloudburstmc.netty.channel.nethernet.NetherNetChannel",
                false,
                cl
            );
            if (!nnChanCls.isInstance(channel)) {
                return;
            }
            Method ofMethod = statsCls.getMethod("of", nnChanCls);
            Object stats = ofMethod.invoke(null, channel);
            if (stats == null) {
                return;
            }
            putStat(data, "nnPath", stats, "path");
            putStat(data, "nnRttMs", stats, "rttMillis");
            putStat(data, "nnRtoMs", stats, "rtoMillis");
            putStat(data, "nnRetransmits", stats, "retransmittedChunks");
            putStat(data, "nnFastRetransmits", stats, "fastRetransmits");
            putStat(data, "nnTimeouts", stats, "timeouts");
            putStat(data, "nnGapReports", stats, "gapReports");
            putStat(data, "nnSendQueueBytes", stats, "sendQueueBytes");
            putStat(data, "nnInFlightChunks", stats, "inFlightChunks");
        } catch (Throwable ignored) {
        }
    }

    private static void putStat(Map<String, String> out, String key, Object target, String method) {
        try {
            Object val = target.getClass().getMethod(method).invoke(target);
            if (val != null) {
                out.put(key, String.valueOf(val));
            }
        } catch (Throwable ignored) {
        }
    }

    private static void forwardDisconnectToMinsCore(Map<String, String> payload) {
        try {
            Class<?> bukkit = Class.forName("org.bukkit.Bukkit");
            Object pm = bukkit.getMethod("getPluginManager").invoke(null);
            if (pm == null) return;
            Object minsCore = pm.getClass().getMethod("getPlugin", String.class).invoke(pm, "MinsCore");
            if (minsCore == null) return;
            minsCore.getClass().getMethod("recordBedrockDisconnect", Map.class).invoke(minsCore, payload);
        } catch (Throwable ignored) {
            // MinsCore not installed or older version — silently ignore
        }
    }

    private static void putNonEmpty(Map<String, String> map, String key, String value) {
        if (value != null && !value.isEmpty()) {
            map.put(key, value);
        }
    }

    private static String stripFormatting(String s) {
        if (s == null) return "";
        return s.replaceAll("§[0-9A-FK-ORa-fk-orx]", "").trim();
    }

    @Subscribe
    public void onPostInitialize(GeyserPostInitializeEvent event) {
        ensureRegistriesLoaded();
        this.logger().info(
            "J2BCompanionExtension v1.2.2 ready (Minecraft 26.3 & Geyser 2.11+ compatible)."
        );
    }
}

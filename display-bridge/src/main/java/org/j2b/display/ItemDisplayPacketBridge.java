package org.j2b.display;

import java.util.function.Predicate;

import com.github.retrooper.packetevents.PacketEvents;
import com.github.retrooper.packetevents.event.PacketListenerAbstract;
import com.github.retrooper.packetevents.event.PacketListenerCommon;
import com.github.retrooper.packetevents.event.PacketListenerPriority;
import com.github.retrooper.packetevents.event.PacketSendEvent;
import com.github.retrooper.packetevents.event.UserDisconnectEvent;
import com.github.retrooper.packetevents.protocol.attribute.Attributes;
import com.github.retrooper.packetevents.protocol.entity.EntityPositionData;
import com.github.retrooper.packetevents.protocol.entity.data.EntityData;
import com.github.retrooper.packetevents.protocol.entity.data.EntityDataTypes;
import com.github.retrooper.packetevents.protocol.entity.type.EntityTypes;
import com.github.retrooper.packetevents.protocol.item.ItemStack;
import com.github.retrooper.packetevents.protocol.packettype.PacketType;
import com.github.retrooper.packetevents.protocol.packettype.PacketTypeCommon;
import com.github.retrooper.packetevents.protocol.player.Equipment;
import com.github.retrooper.packetevents.protocol.player.EquipmentSlot;
import com.github.retrooper.packetevents.protocol.player.User;
import com.github.retrooper.packetevents.protocol.teleport.RelativeFlag;
import com.github.retrooper.packetevents.protocol.vector.positionpath.LinearPositionPath;
import com.github.retrooper.packetevents.protocol.vector.positionpath.PositionPath;
import com.github.retrooper.packetevents.util.Quaternion4f;
import com.github.retrooper.packetevents.util.Vector3d;
import com.github.retrooper.packetevents.util.Vector3f;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerDestroyEntities;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityEquipment;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityHeadLook;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityMetadata;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityPositionSync;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityRelativeMove;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityRelativeMoveAndRotation;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityRotation;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerEntityTeleport;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerSpawnEntity;
import com.github.retrooper.packetevents.wrapper.play.server.WrapperPlayServerUpdateAttributes;
import org.bukkit.plugin.java.JavaPlugin;
import org.bukkit.Bukkit;
import org.bukkit.event.EventHandler;
import org.bukkit.event.HandlerList;
import org.bukkit.event.Listener;
import org.bukkit.event.player.PlayerQuitEvent;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * PacketEvents outbound packet translator that converts Java {@code minecraft:item_display}
 * packets into invisible, marker {@code minecraft:armor_stand} entities wearing the displayed item
 * in the {@code HELMET} slot — strictly for Bedrock (Floodgate) players.
 *
 * <p>Java players are never modified. Unpatched official Geyser-Spigot receives standard Java
 * {@code ArmorStand} packets (head pose, {@code minecraft:scale} attribute, helmet equipment) and
 * renders the exact same furniture transform on Bedrock without requiring a forked Geyser JAR.
 */
final class ItemDisplayPacketBridge extends PacketListenerAbstract implements Listener {
    // Verified MC 26.3 SynchedEntityData indices (Entity: 0..7, LivingEntity: 8..14, ArmorStand: 15..21, Display: 8..22, ItemDisplay: 23..24)
    private static final int META_ENTITY_FLAGS = 0;
    private static final int META_NO_GRAVITY = 5;

    private static final int META_DISPLAY_TRANSLATION = 11;
    private static final int META_DISPLAY_SCALE = 12;
    private static final int META_DISPLAY_LEFT_ROTATION = 13;
    private static final int META_DISPLAY_RIGHT_ROTATION = 14;
    private static final int META_ITEM_DISPLAY_ITEM = 23;
    private static final int META_ITEM_DISPLAY_TYPE = 24;

    private static final int META_ARMOR_STAND_FLAGS = 15;
    private static final int META_ARMOR_STAND_HEAD_POSE = 16;

    // Entity flag 0x20 = Invisible
    private static final byte ENTITY_FLAG_INVISIBLE = 0x20;
    // ArmorStand flags: 0x08 (noBasePlate -> Bedrock ADMIRING) | 0x10 (marker -> 0x0 hitbox, PASS interact)
    // small=false (bit 0x01 off), arms=false (bit 0x04 off -> Bedrock ANGRY)
    private static final byte ARMOR_STAND_FLAGS_NO_BASE_MARKER = 0x08 | 0x10;

    private final JavaPlugin plugin;
    private final Predicate<UUID> platformBridge;
    private final Map<UUID, ConcurrentHashMap<Integer, DisplayState>> trackedByPlayer = new ConcurrentHashMap<>();
    private final AtomicLong translatedSpawns = new AtomicLong();

    private PacketListenerCommon registeredListener;

    ItemDisplayPacketBridge(JavaPlugin plugin, Predicate<UUID> platformBridge) {
        super(PacketListenerPriority.NORMAL);
        this.plugin = plugin;
        this.platformBridge = platformBridge;
    }

    void register() {
        this.registeredListener = PacketEvents.getAPI().getEventManager().registerListener(this);
        Bukkit.getPluginManager().registerEvents(this, plugin);
    }

    void unregister() {
        if (registeredListener != null) {
            PacketEvents.getAPI().getEventManager().unregisterListener(registeredListener);
            registeredListener = null;
        }
        HandlerList.unregisterAll(this);
        trackedByPlayer.clear();
    }

    int trackedEntityCount() {
        int sum = 0;
        for (ConcurrentHashMap<Integer, DisplayState> map : trackedByPlayer.values()) {
            sum += map.size();
        }
        return sum;
    }

    long translatedSpawnCount() {
        return translatedSpawns.get();
    }

    @EventHandler
    public void onPlayerQuit(PlayerQuitEvent event) {
        UUID uuid = event.getPlayer().getUniqueId();
        trackedByPlayer.remove(uuid);
    }

    @Override
    public void onUserDisconnect(UserDisconnectEvent event) {
        User user = event.getUser();
        if (user != null && user.getUUID() != null) {
            UUID uuid = user.getUUID();
            trackedByPlayer.remove(uuid);
        }
    }

    @Override
    public void onPacketSend(PacketSendEvent event) {
        if (event.isCancelled()) {
            return;
        }
        PacketTypeCommon type = event.getPacketType();
        if (!isRelevantPacket(type)) {
            return;
        }
        User user = event.getUser();
        if (user == null) {
            return;
        }
        UUID uuid = user.getUUID();
        if (uuid == null || (type != PacketType.Play.Server.SPAWN_ENTITY && !trackedByPlayer.containsKey(uuid))) {
            return;
        }

        if (type == PacketType.Play.Server.SPAWN_ENTITY) {
            handleSpawnEntity(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_METADATA) {
            handleEntityMetadata(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_TELEPORT) {
            handleEntityTeleport(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_POSITION_SYNC) {
            handleEntityPositionSync(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_RELATIVE_MOVE) {
            handleEntityRelativeMove(event, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_RELATIVE_MOVE_AND_ROTATION) {
            handleEntityRelativeMoveAndRotation(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_ROTATION) {
            handleEntityRotation(event, user, uuid);
        } else if (type == PacketType.Play.Server.ENTITY_HEAD_LOOK) {
            handleEntityHeadLook(event, uuid);
        } else if (type == PacketType.Play.Server.DESTROY_ENTITIES) {
            handleDestroyEntities(event, uuid);
        } else if (type == PacketType.Play.Server.RESPAWN || type == PacketType.Play.Server.JOIN_GAME) {
            trackedByPlayer.remove(uuid);
        }
    }

    private static boolean isRelevantPacket(PacketTypeCommon type) {
        return type == PacketType.Play.Server.SPAWN_ENTITY
                || type == PacketType.Play.Server.ENTITY_METADATA
                || type == PacketType.Play.Server.ENTITY_TELEPORT
                || type == PacketType.Play.Server.ENTITY_POSITION_SYNC
                || type == PacketType.Play.Server.ENTITY_RELATIVE_MOVE
                || type == PacketType.Play.Server.ENTITY_RELATIVE_MOVE_AND_ROTATION
                || type == PacketType.Play.Server.ENTITY_ROTATION
                || type == PacketType.Play.Server.ENTITY_HEAD_LOOK
                || type == PacketType.Play.Server.DESTROY_ENTITIES
                || type == PacketType.Play.Server.RESPAWN
                || type == PacketType.Play.Server.JOIN_GAME;
    }

    private void handleSpawnEntity(PacketSendEvent event, User user, UUID uuid) {
        WrapperPlayServerSpawnEntity wrapper = new WrapperPlayServerSpawnEntity(event);
        if (wrapper.getEntityType() != EntityTypes.ITEM_DISPLAY || !platformBridge.test(uuid)) {
            return;
        }
        int entityId = wrapper.getEntityId();
        Vector3d pos = wrapper.getPosition();
        float yaw = wrapper.getYaw();
        float pitch = wrapper.getPitch();

        DisplayState state = new DisplayState(pos.getX(), pos.getY(), pos.getZ(), yaw, pitch);
        trackedByPlayer.computeIfAbsent(uuid, ignored -> new ConcurrentHashMap<>()).put(entityId, state);
        translatedSpawns.incrementAndGet();

        double[] adj = state.adjustedPosition();
        float byaw = ItemDisplayMath.bedrockYaw(yaw);
        List<EntityData<?>> initialMeta = buildArmorStandMetadata(state);

        wrapper.setEntityType(EntityTypes.ARMOR_STAND);
        wrapper.setPosition(new Vector3d(adj[0], adj[1], adj[2]));
        wrapper.setYaw(byaw);
        wrapper.setHeadYaw(byaw);
        wrapper.setPitch(0.0f);
        wrapper.setData(0);
        event.markForReEncode(true);

        event.getTasksAfterSend().add(() ->
                user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, initialMeta))
        );
    }

    private void handleEntityMetadata(PacketSendEvent event, User user, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityMetadata wrapper = new WrapperPlayServerEntityMetadata(event);
        int entityId = wrapper.getEntityId();
        DisplayState state = tracked.get(entityId);
        if (state == null) {
            return;
        }

        boolean sendScale;
        float targetScale;
        boolean sendTeleport;
        Vector3d teleportPos;
        float teleportYaw;
        boolean sendEquipment;
        ItemStack helmetItem;
        List<EntityData<?>> armorStandMeta;

        synchronized (state) {
            boolean posChanged = false;
            boolean itemChanged = false;
            boolean invisChanged = false;

            List<EntityData<?>> incoming = wrapper.getEntityMetadata();
            if (incoming != null) {
                for (EntityData<?> data : incoming) {
                    Object val = data.getValue();
                    switch (data.getIndex()) {
                        case META_ENTITY_FLAGS -> {
                            if (val instanceof Number n) {
                                boolean newInvis = (n.byteValue() & ENTITY_FLAG_INVISIBLE) != 0;
                                if (newInvis != state.displayInvisible) {
                                    state.displayInvisible = newInvis;
                                    invisChanged = true;
                                }
                            }
                        }
                        case META_DISPLAY_TRANSLATION -> {
                            if (val instanceof Vector3f v) {
                                if (v.x != state.tx || v.y != state.ty || v.z != state.tz) {
                                    state.tx = v.x;
                                    state.ty = v.y;
                                    state.tz = v.z;
                                    posChanged = true;
                                }
                            }
                        }
                        case META_DISPLAY_SCALE -> {
                            if (val instanceof Vector3f v) {
                                if (v.x != state.sx || v.y != state.sy || v.z != state.sz) {
                                    state.sx = v.x;
                                    state.sy = v.y;
                                    state.sz = v.z;
                                    posChanged = true;
                                }
                            }
                        }
                        case META_DISPLAY_LEFT_ROTATION -> {
                            if (val instanceof Quaternion4f q) {
                                state.lx = q.getX();
                                state.ly = q.getY();
                                state.lz = q.getZ();
                                state.lw = q.getW();
                            }
                        }
                        case META_DISPLAY_RIGHT_ROTATION -> {
                            if (val instanceof Quaternion4f q) {
                                state.rx = q.getX();
                                state.ry = q.getY();
                                state.rz = q.getZ();
                                state.rw = q.getW();
                            }
                        }
                        case META_ITEM_DISPLAY_ITEM -> {
                            if (val instanceof ItemStack stack) {
                                state.displayedItem = stack.copy();
                                itemChanged = true;
                            } else if (val == null) {
                                state.displayedItem = ItemStack.EMPTY;
                                itemChanged = true;
                            }
                        }
                        case META_ITEM_DISPLAY_TYPE -> {
                            if (val instanceof Number n) {
                                state.displayType = n.byteValue();
                            }
                        }
                        default -> {
                            // Ignore Display-only fields (interpolation, billboard, brightness, shadow, view range, etc.)
                        }
                    }
                }
            }

            targetScale = state.effectiveScale();
            sendScale = Math.abs(targetScale - state.lastSentScale) > 1e-4f;
            if (sendScale) {
                state.lastSentScale = targetScale;
                posChanged = true;
            }

            sendTeleport = posChanged;
            double[] adj = state.adjustedPosition();
            teleportPos = new Vector3d(adj[0], adj[1], adj[2]);
            teleportYaw = ItemDisplayMath.bedrockYaw(state.yaw);

            sendEquipment = itemChanged || invisChanged;
            helmetItem = (!state.displayInvisible && state.displayedItem != null)
                    ? state.displayedItem.copy()
                    : ItemStack.EMPTY;

            armorStandMeta = buildArmorStandMetadata(state);
        }

        wrapper.setEntityMetadata(armorStandMeta);
        event.markForReEncode(true);

        if (sendScale || sendTeleport || sendEquipment) {
            event.getTasksAfterSend().add(() -> {
                if (sendScale) {
                    WrapperPlayServerUpdateAttributes.Property prop = new WrapperPlayServerUpdateAttributes.Property(
                            Attributes.SCALE,
                            targetScale,
                            Collections.emptyList()
                    );
                    user.sendPacketSilently(new WrapperPlayServerUpdateAttributes(entityId, List.of(prop)));
                }
                if (sendTeleport) {
                    user.sendPacketSilently(new WrapperPlayServerEntityTeleport(
                            entityId,
                            teleportPos,
                            Vector3d.zero(),
                            teleportYaw,
                            0.0f,
                            RelativeFlag.NONE,
                            false
                    ));
                }
                if (sendEquipment) {
                    user.sendPacketSilently(new WrapperPlayServerEntityEquipment(
                            entityId,
                            List.of(new Equipment(EquipmentSlot.HELMET, helmetItem))
                    ));
                }
            });
        }
    }

    private void handleEntityTeleport(PacketSendEvent event, User user, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityTeleport wrapper = new WrapperPlayServerEntityTeleport(event);
        int entityId = wrapper.getEntityId();
        DisplayState state = tracked.get(entityId);
        if (state == null) {
            return;
        }

        Vector3d adjPos;
        float byaw;
        boolean pitchChanged;
        List<EntityData<?>> headPoseMeta = null;

        synchronized (state) {
            RelativeFlag rel = wrapper.getRelativeFlags();
            Vector3d pos = wrapper.getPosition();
            state.x = (rel != null && rel.has(RelativeFlag.X)) ? state.x + pos.getX() : pos.getX();
            state.y = (rel != null && rel.has(RelativeFlag.Y)) ? state.y + pos.getY() : pos.getY();
            state.z = (rel != null && rel.has(RelativeFlag.Z)) ? state.z + pos.getZ() : pos.getZ();

            float newYaw = (rel != null && rel.has(RelativeFlag.YAW)) ? state.yaw + wrapper.getYaw() : wrapper.getYaw();
            float newPitch = (rel != null && rel.has(RelativeFlag.PITCH)) ? state.pitch + wrapper.getPitch() : wrapper.getPitch();
            pitchChanged = Math.abs(newPitch - state.pitch) > 1e-4f;
            state.yaw = newYaw;
            state.pitch = newPitch;

            double[] adj = state.adjustedPosition();
            adjPos = new Vector3d(adj[0], adj[1], adj[2]);
            byaw = ItemDisplayMath.bedrockYaw(state.yaw);
            if (pitchChanged) {
                headPoseMeta = buildHeadPoseMetadata(state);
            }
        }

        wrapper.setPosition(adjPos);
        wrapper.setDeltaMovement(Vector3d.zero());
        wrapper.setYaw(byaw);
        wrapper.setPitch(0.0f);
        wrapper.setRelativeFlags(RelativeFlag.NONE);
        event.markForReEncode(true);

        if (pitchChanged) {
            List<EntityData<?>> meta = headPoseMeta;
            event.getTasksAfterSend().add(() ->
                    user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, meta))
            );
        }
    }

    private void handleEntityPositionSync(PacketSendEvent event, User user, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityPositionSync wrapper = new WrapperPlayServerEntityPositionSync(event);
        int entityId = wrapper.getId();
        DisplayState state = tracked.get(entityId);
        if (state == null) {
            return;
        }

        Vector3d adjPos;
        float byaw;
        boolean pitchChanged;
        List<EntityData<?>> headPoseMeta = null;

        synchronized (state) {
            PositionPath path = wrapper.getPosition();
            Vector3d endPos = (path != null && path.getEndPosition() != null)
                    ? path.getEndPosition()
                    : wrapper.getValues().getPosition();
            state.x = endPos.getX();
            state.y = endPos.getY();
            state.z = endPos.getZ();

            float newYaw = wrapper.getYRot();
            float newPitch = wrapper.getXRot();
            pitchChanged = Math.abs(newPitch - state.pitch) > 1e-4f;
            state.yaw = newYaw;
            state.pitch = newPitch;

            double[] adj = state.adjustedPosition();
            adjPos = new Vector3d(adj[0], adj[1], adj[2]);
            byaw = ItemDisplayMath.bedrockYaw(state.yaw);
            if (pitchChanged) {
                headPoseMeta = buildHeadPoseMetadata(state);
            }
        }

        // On MC 26.3+, WrapperPlayServerEntityPositionSync.write() serializes getPosition() + yRot + xRot,
        // while pre-26.3 uses getValues(). Update BOTH so encoding is accurate across versions.
        wrapper.setValues(new EntityPositionData(adjPos, Vector3d.zero(), byaw, 0.0f));
        wrapper.setPosition(new LinearPositionPath(adjPos));
        wrapper.setYRot(byaw);
        wrapper.setXRot(0.0f);
        wrapper.setYHeadRot(byaw);
        event.markForReEncode(true);

        if (pitchChanged) {
            List<EntityData<?>> meta = headPoseMeta;
            event.getTasksAfterSend().add(() ->
                    user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, meta))
            );
        }
    }

    private void handleEntityRelativeMove(PacketSendEvent event, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityRelativeMove wrapper = new WrapperPlayServerEntityRelativeMove(event);
        DisplayState state = tracked.get(wrapper.getEntityId());
        if (state == null) {
            return;
        }
        synchronized (state) {
            state.x += wrapper.getDeltaX();
            state.y += wrapper.getDeltaY();
            state.z += wrapper.getDeltaZ();
        }
    }

    private void handleEntityRelativeMoveAndRotation(PacketSendEvent event, User user, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityRelativeMoveAndRotation wrapper = new WrapperPlayServerEntityRelativeMoveAndRotation(event);
        int entityId = wrapper.getEntityId();
        DisplayState state = tracked.get(entityId);
        if (state == null) {
            return;
        }

        boolean needsAbsoluteTeleport;
        Vector3d adjPos;
        float byaw;
        boolean pitchChanged;
        List<EntityData<?>> headPoseMeta = null;

        synchronized (state) {
            state.x += wrapper.getDeltaX();
            state.y += wrapper.getDeltaY();
            state.z += wrapper.getDeltaZ();
            float newYaw = wrapper.getYaw();
            float newPitch = wrapper.getPitch();
            pitchChanged = Math.abs(newPitch - state.pitch) > 1e-4f;
            state.yaw = newYaw;
            state.pitch = newPitch;

            needsAbsoluteTeleport = state.hasNonZeroTranslation();
            double[] adj = state.adjustedPosition();
            adjPos = new Vector3d(adj[0], adj[1], adj[2]);
            byaw = ItemDisplayMath.bedrockYaw(state.yaw);
            if (pitchChanged) {
                headPoseMeta = buildHeadPoseMetadata(state);
            }
        }

        if (needsAbsoluteTeleport) {
            // Rotating a non-zero translation shifts the ArmorStand's world offset.
            // Cancel relative move and send absolute teleport directly (do not rely on tasksAfterSend when cancelled).
            event.setCancelled(true);
            user.sendPacketSilently(new WrapperPlayServerEntityTeleport(
                    entityId, adjPos, Vector3d.zero(), byaw, 0.0f, RelativeFlag.NONE, false
            ));
            if (pitchChanged) {
                user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, headPoseMeta));
            }
            return;
        }

        wrapper.setYaw(byaw);
        wrapper.setPitch(0.0f);
        event.markForReEncode(true);

        if (pitchChanged) {
            List<EntityData<?>> meta = headPoseMeta;
            event.getTasksAfterSend().add(() ->
                    user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, meta))
            );
        }
    }

    private void handleEntityRotation(PacketSendEvent event, User user, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityRotation wrapper = new WrapperPlayServerEntityRotation(event);
        int entityId = wrapper.getEntityId();
        DisplayState state = tracked.get(entityId);
        if (state == null) {
            return;
        }

        boolean needsTeleport;
        Vector3d adjPos;
        float byaw;
        boolean pitchChanged;
        List<EntityData<?>> headPoseMeta = null;

        synchronized (state) {
            float newYaw = wrapper.getYaw();
            float newPitch = wrapper.getPitch();
            pitchChanged = Math.abs(newPitch - state.pitch) > 1e-4f;
            state.yaw = newYaw;
            state.pitch = newPitch;

            needsTeleport = state.hasNonZeroTranslation();
            double[] adj = state.adjustedPosition();
            adjPos = new Vector3d(adj[0], adj[1], adj[2]);
            byaw = ItemDisplayMath.bedrockYaw(state.yaw);
            if (pitchChanged) {
                headPoseMeta = buildHeadPoseMetadata(state);
            }
        }

        wrapper.setYaw(byaw);
        wrapper.setPitch(0.0f);
        event.markForReEncode(true);

        if (needsTeleport || pitchChanged) {
            List<EntityData<?>> meta = headPoseMeta;
            event.getTasksAfterSend().add(() -> {
                if (needsTeleport) {
                    user.sendPacketSilently(new WrapperPlayServerEntityTeleport(
                            entityId, adjPos, Vector3d.zero(), byaw, 0.0f, RelativeFlag.NONE, false
                    ));
                }
                if (pitchChanged) {
                    user.sendPacketSilently(new WrapperPlayServerEntityMetadata(entityId, meta));
                }
            });
        }
    }

    private void handleEntityHeadLook(PacketSendEvent event, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerEntityHeadLook wrapper = new WrapperPlayServerEntityHeadLook(event);
        DisplayState state = tracked.get(wrapper.getEntityId());
        if (state == null) {
            return;
        }
        float byaw;
        synchronized (state) {
            byaw = ItemDisplayMath.bedrockYaw(state.yaw);
        }
        wrapper.setHeadYaw(byaw);
        event.markForReEncode(true);
    }

    private void handleDestroyEntities(PacketSendEvent event, UUID uuid) {
        ConcurrentHashMap<Integer, DisplayState> tracked = trackedByPlayer.get(uuid);
        if (tracked == null || tracked.isEmpty()) {
            return;
        }
        WrapperPlayServerDestroyEntities wrapper = new WrapperPlayServerDestroyEntities(event);
        int[] ids = wrapper.getEntityIds();
        if (ids != null) {
            for (int id : ids) {
                tracked.remove(id);
            }
        }
    }

    private static List<EntityData<?>> buildArmorStandMetadata(DisplayState state) {
        float[] headPose = ItemDisplayMath.computeHeadPose(
                state.pitch,
                state.lx, state.ly, state.lz, state.lw,
                state.rx, state.ry, state.rz, state.rw
        );
        List<EntityData<?>> list = new ArrayList<>(4);
        list.add(new EntityData<>(META_ENTITY_FLAGS, EntityDataTypes.BYTE, ENTITY_FLAG_INVISIBLE));
        list.add(new EntityData<>(META_NO_GRAVITY, EntityDataTypes.BOOLEAN, Boolean.TRUE));
        list.add(new EntityData<>(META_ARMOR_STAND_FLAGS, EntityDataTypes.BYTE, ARMOR_STAND_FLAGS_NO_BASE_MARKER));
        list.add(new EntityData<>(META_ARMOR_STAND_HEAD_POSE, EntityDataTypes.ROTATION,
                new Vector3f(headPose[0], headPose[1], headPose[2])));
        return list;
    }

    private static List<EntityData<?>> buildHeadPoseMetadata(DisplayState state) {
        float[] headPose = ItemDisplayMath.computeHeadPose(
                state.pitch,
                state.lx, state.ly, state.lz, state.lw,
                state.rx, state.ry, state.rz, state.rw
        );
        return List.of(new EntityData<>(
                META_ARMOR_STAND_HEAD_POSE,
                EntityDataTypes.ROTATION,
                new Vector3f(headPose[0], headPose[1], headPose[2])
        ));
    }

    private static final class DisplayState {
        double x, y, z;
        float yaw, pitch;
        float tx, ty, tz;
        float sx = 1.0f, sy = 1.0f, sz = 1.0f;
        float lx, ly, lz, lw = 1.0f;
        float rx, ry, rz, rw = 1.0f;
        ItemStack displayedItem;
        byte displayType;
        boolean displayInvisible;
        float lastSentScale = 1.0f;

        DisplayState(double x, double y, double z, float yaw, float pitch) {
            this.x = x;
            this.y = y;
            this.z = z;
            this.yaw = yaw;
            this.pitch = pitch;
        }

        float effectiveScale() {
            return ItemDisplayMath.effectiveScale(sx, sy, sz);
        }

        boolean hasNonZeroTranslation() {
            return Math.abs(tx) > 1e-6f || Math.abs(ty) > 1e-6f || Math.abs(tz) > 1e-6f;
        }

        double[] adjustedPosition() {
            return ItemDisplayMath.adjustedPosition(x, y, z, tx, ty, tz, yaw, pitch, effectiveScale());
        }
    }
}

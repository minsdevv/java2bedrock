package org.j2b.display;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Predicate;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;
import org.bukkit.plugin.java.JavaPlugin;

public final class DisplayPlugin extends JavaPlugin {
    private final List<Predicate<UUID>> detectors = new ArrayList<>();
    private final List<String> providers = new ArrayList<>();
    private ItemDisplayPacketBridge bridge;

    @Override
    public void onEnable() {
        if (getServer().getPluginManager().isPluginEnabled("MinsCore")) {
            getLogger().warning("Use only one bridge. Disable bedrock-item-display in MinsCore.");
        }
        detect("floodgate", "org.geysermc.floodgate.api.FloodgateApi", "getInstance", "isFloodgatePlayer");
        detect("Geyser-Spigot", "org.geysermc.geyser.api.GeyserApi", "api", "connectionByUuid");
        if (detectors.isEmpty()) {
            getLogger().severe("Install Floodgate or Geyser-Spigot on this backend. Disabling bridge.");
            getServer().getPluginManager().disablePlugin(this);
            return;
        }
        bridge = new ItemDisplayPacketBridge(this, this::isBedrock);
        bridge.register();
        getLogger().info("ItemDisplay bridge ready via " + providers);
    }

    // Resolve optional APIs once. A missing provider must never affect Java players.
    private void detect(String name, String api, String factory, String lookup) {
        Plugin plugin = getServer().getPluginManager().getPlugin(name);
        if (plugin == null || !plugin.isEnabled()) return;
        try {
            Class<?> type = Class.forName(api, true, plugin.getClass().getClassLoader());
            Method instance = type.getMethod(factory);
            Method check = type.getMethod(lookup, UUID.class);
            AtomicBoolean warned = new AtomicBoolean();
            detectors.add(id -> {
                try {
                    Object service = instance.invoke(null);
                    if (service == null) return false;
                    Object result = check.invoke(service, id);
                    return result instanceof Boolean flag ? flag : result != null;
                } catch (ReflectiveOperationException | RuntimeException error) {
                    if (warned.compareAndSet(false, true)) getLogger().warning(name + " lookup failed: " + error);
                    return false;
                }
            });
            providers.add(name);
        } catch (ReflectiveOperationException | LinkageError error) {
            getLogger().warning(name + " API unavailable: " + error);
        }
    }

    private boolean isBedrock(UUID id) {
        for (Predicate<UUID> detector : detectors) {
            if (detector.test(id)) return true;
        }
        return false;
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (args.length > 1) return false;
        sender.sendMessage("J2BDisplayBridge " + getPluginMeta().getVersion() + " via " + providers
                + " | tracked=" + bridge.trackedEntityCount() + " | translated=" + bridge.translatedSpawnCount());
        if (args.length == 1) {
            Player viewer = getServer().getPlayerExact(args[0]);
            sender.sendMessage(viewer == null ? "Player offline" : viewer.getName() + " Bedrock=" + isBedrock(viewer.getUniqueId()));
        }
        return true;
    }

    @Override
    public void onDisable() {
        if (bridge != null) bridge.unregister();
    }
}

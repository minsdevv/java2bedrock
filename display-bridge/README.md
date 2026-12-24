# J2BDisplayBridge

[Download J2BDisplayBridge 1.0.0](https://github.com/minsdevv/java2bedrock/releases/download/display-bridge-v1.0.0/J2BDisplayBridge-1.0.0.jar)

A small Paper plugin for Java2Bedrock furniture. It translates ItemDisplay packets for Bedrock viewers into invisible marker armor stands wearing the model. Java players keep the original displays. No persistent entities are added to the world.

## Installation

1. Use a Paper or Purpur **26.3** backend with [PacketEvents 2.15.1 for Spigot](https://modrinth.com/plugin/packetevents). Other protocol versions are untested.
2. Install [Geyser-Spigot or Floodgate](https://geysermc.org/download) on the backend. For proxy or standalone Geyser, configure Floodgate on the backend to receive player data from your proxy or Geyser.
3. Put the bridge JAR in the backend's `plugins/` directory. Disable any other ItemDisplay translator, including MinsCore's `bedrock-item-display`. The Geyser Companion extension is separate and optional.
4. Install the [converted resource pack and Geyser mappings](../README.md#chuyển-furniture-oraxen-sang-itemdisplay), then fully restart the backend. No bridge configuration is needed.

## Check a viewer

Run `/j2bdisplay` in the console or as an operator (permission `j2bdisplay.status`). Use `/j2bdisplay playerName` with an online player's exact name, including the Floodgate prefix. Expect `Bedrock=true` on Bedrock. Walk out of tracking range and back in near furniture.

- `tracked` counts active viewer/display pairs. `translated` counts translated spawns since startup.
- If detection fails, check backend Floodgate forwarding or local Geyser-Spigot. Without a provider the plugin disables itself.
- If the counter increases but the item looks wrong, check the active Bedrock pack, head-slot attachable and item mapping.

All ItemDisplays are processed for Bedrock viewers, including those from other plugins. Nonuniform scale is approximated by a single scale. Seat positions, hitboxes and interactions are controlled by the furniture plugin. To uninstall, remove the JAR and restart.

## Build

From this directory with Maven and JDK 25 or newer, run `mvn package` then `java -cp target/classes tests/TransformCheck.java`. The plugin is in `target/`.

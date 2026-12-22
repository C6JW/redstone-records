package wrjudge;

import com.google.gson.*;
import com.mojang.brigadier.exceptions.CommandSyntaxException;
import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerLifecycleEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerTickEvents;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.TagParser;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.Container;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.item.FallingBlockEntity;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.*;
import net.minecraft.world.level.block.piston.*;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.phys.AABB;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;

public class WrJudgeMod implements ModInitializer {
    public static final Logger LOGGER = LoggerFactory.getLogger("wrjudge");
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().create();

    private JsonObject job;
    private Path resultPath;
    private boolean active = false;

    // Arena & state machine
    private enum Phase {
        INIT,
        START_MODE,
        INITIAL_SETTLE,
        TRIGGER_OP,
        WATCH_OP,
        DONE
    }

    private Phase phase = Phase.INIT;
    private List<String> modes = new ArrayList<>();
    private int modeIdx = 0;
    private int cycles = 3;
    private int cycleIdx = 0;
    private boolean opIsOpen = true;
    private int settleTicks = 40;
    private int maxOpTicks = 6000;

    private int ox, oy, oz;
    private int dimX, dimY, dimZ;
    private int openMinX, openMinY, openMinZ, openMaxX, openMaxY, openMaxZ;
    private int hallMinX, hallMinY, hallMinZ, hallMaxX, hallMaxY, hallMaxZ;
    private int scanMinX, scanMinY, scanMinZ, scanMaxX, scanMaxY, scanMaxZ;

    private BlockPos inputDevicePos;
    private BlockPos inputSupportPos;
    private BlockPos repeaterPos;
    private BlockPos repeaterDrivePos;
    private String inputType = "lever";
    private String inputDeviceStateStr;
    private String repeaterStateStr;
    private boolean repeaterPowered = false;

    private Set<Long> excludedFromBbox = new HashSet<>();
    private Set<Long> wallPosSet = new HashSet<>();

    // Per-mode tracking
    private long phaseStartTick = 0;
    private long opStartTick = 0;
    private long lastChangeTick = 0;
    private long firstTargetReachedTick = -1;
    private long lastVisibleChangeTick = -1;
    private Map<Long, BlockState> prevStates = new HashMap<>();

    private int cumMinX, cumMinY, cumMinZ, cumMaxX, cumMaxY, cumMaxZ;
    private boolean hasCumBbox = false;
    private int baselineItems = 0;
    private int droppedItemsMax = 0;
    private int nonItemEntitiesMax = 0;
    private int fallingBlocksMax = 0;
    private int flushViolations = 0;
    private int closedFenceGatesFound = 0;
    private int openFenceGatesInOpening = 0;
    private boolean initialClosedValid = false;
    private boolean initialStateValid = false;
    private boolean startedOpen = false;
    private int opsInCycle = 0;
    private boolean seamlessOpenValid = true;
    private boolean seamlessClosedValid = true;
    private List<JsonObject> cycleResults = new ArrayList<>();
    private List<JsonObject> modeResults = new ArrayList<>();
    private List<String> errors = new ArrayList<>();

    // Cycle-1 video trace capture (headless open/close preview)
    private boolean recordVideo = false;
    private int maxVideoTicks = 400;
    private Path videoTracePath = null;
    private boolean videoRecording = false;
    private boolean videoAborted = false;
    private boolean videoWritten = false;
    private String videoSkipReason = null;
    private int videoActiveTicks = 0;
    private int videoHoldTicks = 0;
    private final Map<String, Integer> videoPaletteIndex = new LinkedHashMap<>();
    private final List<String> videoPalette = new ArrayList<>();
    private final List<int[]> videoInitial = new ArrayList<>();
    private final List<JsonObject> videoFrames = new ArrayList<>();
    private final List<int[]> currentTickChanges = new ArrayList<>();

    @Override
    public void onInitialize() {
        String jobPathStr = System.getProperty("wrjudge.job");
        if (jobPathStr == null || jobPathStr.isBlank()) {
            LOGGER.info("[wrjudge] No -Dwrjudge.job set; standing by.");
            return;
        }
        try {
            String raw = Files.readString(Path.of(jobPathStr), StandardCharsets.UTF_8);
            job = JsonParser.parseString(raw).getAsJsonObject();
            resultPath = Path.of(job.get("result_path").getAsString());
            active = true;
            LOGGER.info("[wrjudge] Loaded job from {}", jobPathStr);
        } catch (Exception e) {
            LOGGER.error("[wrjudge] Failed to load job: {}", e.getMessage(), e);
            return;
        }

        ServerLifecycleEvents.SERVER_STARTED.register(this::onServerStarted);
        ServerTickEvents.START_SERVER_TICK.register(this::onStartTick);
        ServerTickEvents.END_SERVER_TICK.register(this::onEndTick);
    }

    private void onServerStarted(MinecraftServer server) {
        if (!active) return;
        try {
            ServerLevel level = server.overworld();
            var cmds = server.getCommands();
            var src = server.createCommandSourceStack();
            cmds.performPrefixedCommand(src, "/gamerule doDaylightCycle false");
            cmds.performPrefixedCommand(src, "/gamerule doWeatherCycle false");
            cmds.performPrefixedCommand(src, "/gamerule doMobSpawning false");
            cmds.performPrefixedCommand(src, "/gamerule randomTickSpeed 0");
            cmds.performPrefixedCommand(src, "/gamerule doFireTick false");
            cmds.performPrefixedCommand(src, "/time set 6000");
            cmds.performPrefixedCommand(src, "/weather clear");

            JsonArray orig = job.getAsJsonArray("origin");
            ox = orig.get(0).getAsInt();
            oy = orig.get(1).getAsInt();
            oz = orig.get(2).getAsInt();

            JsonArray dims = job.getAsJsonArray("dimensions");
            dimX = dims.get(0).getAsInt();
            dimY = dims.get(1).getAsInt();
            dimZ = dims.get(2).getAsInt();

            JsonObject opening = job.getAsJsonObject("opening");
            JsonArray omin = opening.getAsJsonArray("min");
            JsonArray omax = opening.getAsJsonArray("max");
            openMinX = omin.get(0).getAsInt(); openMinY = omin.get(1).getAsInt(); openMinZ = omin.get(2).getAsInt();
            openMaxX = omax.get(0).getAsInt(); openMaxY = omax.get(1).getAsInt(); openMaxZ = omax.get(2).getAsInt();

            JsonObject hall = job.has("hallway") ? job.getAsJsonObject("hallway") : opening;
            JsonArray hmin = hall.getAsJsonArray("min");
            JsonArray hmax = hall.getAsJsonArray("max");
            hallMinX = hmin.get(0).getAsInt(); hallMinY = hmin.get(1).getAsInt(); hallMinZ = hmin.get(2).getAsInt();
            hallMaxX = hmax.get(0).getAsInt(); hallMaxY = hmax.get(1).getAsInt(); hallMaxZ = hmax.get(2).getAsInt();

            cycles = job.has("cycles") ? job.get("cycles").getAsInt() : 3;
            settleTicks = job.has("settle_ticks") ? job.get("settle_ticks").getAsInt() : 40;
            maxOpTicks = job.has("max_op_ticks") ? job.get("max_op_ticks").getAsInt() : 6000;
            recordVideo = job.has("record_video") && job.get("record_video").getAsBoolean();
            maxVideoTicks = job.has("max_video_ticks") ? job.get("max_video_ticks").getAsInt() : 400;
            videoTracePath = (job.has("video_trace_path") && !job.get("video_trace_path").isJsonNull())
                    ? Path.of(job.get("video_trace_path").getAsString()) : null;

            modes.clear();
            for (JsonElement el : job.getAsJsonArray("modes")) {
                modes.add(el.getAsString());
            }

            // Force-load chunks covering arena + margin
            int cMinX = (ox - 24) >> 4;
            int cMaxX = (ox + dimX + 24) >> 4;
            int cMinZ = (oz - 24) >> 4;
            int cMaxZ = (oz + dimZ + 24) >> 4;
            for (int cx = cMinX; cx <= cMaxX; cx++) {
                for (int cz = cMinZ; cz <= cMaxZ; cz++) {
                    level.setChunkForced(cx, cz, true);
                }
            }

            modeIdx = 0;
            phase = Phase.START_MODE;
            // Sprint at max CPU speed!
            cmds.performPrefixedCommand(src, "/tick sprint 1000000");
            LOGGER.info("[wrjudge] Started sprint judging {} modes x {} cycles at ({},{},{})",
                    modes.size(), cycles, ox, oy, oz);
        } catch (Exception e) {
            errors.add("onServerStarted: " + e);
            finishAndHalt(server);
        }
    }

    private void onStartTick(MinecraftServer server) {
        if (!active || phase == Phase.DONE) return;
        ServerLevel level = server.overworld();
        long gt = level.getGameTime();

        try {
            if (phase == Phase.START_MODE) {
                if (modeIdx >= modes.size()) {
                    finishAndHalt(server);
                    return;
                }
                setupMode(level, modes.get(modeIdx), gt);
                snapshotAll(level);
                phase = Phase.INITIAL_SETTLE;
                phaseStartTick = gt;
                lastChangeTick = gt;
                return;
            }

            if (phase == Phase.TRIGGER_OP) {
                String mode = modes.get(modeIdx);
                boolean isRepeater = mode.contains("repeater");
                triggerInput(level, isRepeater);
                opStartTick = gt;
                lastChangeTick = gt;
                firstTargetReachedTick = -1;
                lastVisibleChangeTick = gt;
                phase = Phase.WATCH_OP;
            }
        } catch (Exception e) {
            LOGGER.error("[wrjudge] Error in onStartTick: {}", e.getMessage(), e);
            errors.add("onStartTick[" + modes.get(Math.min(modeIdx, modes.size() - 1)) + "]: " + e);
            finishAndHalt(server);
        }
    }

    private void onEndTick(MinecraftServer server) {
        if (!active || phase == Phase.DONE) return;
        ServerLevel level = server.overworld();
        long gt = level.getGameTime();

        try {
            if (phase == Phase.INITIAL_SETTLE) {
                if (scanDiffsAndUpdateBbox(level, gt)) {
                    lastChangeTick = gt;
                }
                boolean settled = (gt - lastChangeTick) >= settleTicks;
                boolean timedOut = (gt - phaseStartTick) >= Math.max(400, settleTicks * 4);
                if (settled || timedOut) {
                    snapshotAll(level);
                    baselineItems = countContainerItems(level);
                    boolean closedOk = checkClosedState(level);
                    boolean openOk = !closedOk && checkOpenState(level);
                    if (closedOk) {
                        initialClosedValid = true;
                        initialStateValid = true;
                        startedOpen = false;
                    } else if (openOk) {
                        initialClosedValid = true;
                        initialStateValid = true;
                        startedOpen = true;
                    } else {
                        initialClosedValid = false;
                        initialStateValid = false;
                        startedOpen = false;
                        errors.add("Mode " + modes.get(modeIdx) + ": initial state invalid (" + diagnoseClosedState(level) + ")");
                    }
                    scanCumBboxAndFlush(level, false);
                    cycleIdx = 0;
                    opsInCycle = 0;
                    opIsOpen = !startedOpen;
                    cycleResults = new ArrayList<>();
                    if (recordVideo && modeIdx == 0 && videoTracePath != null) {
                        startVideoCapture(level);
                    }
                    phase = Phase.TRIGGER_OP;
                }
                return;
            }

            if (phase == Phase.WATCH_OP) {
                long elapsed = gt - opStartTick;
                if (videoRecording && !videoAborted) {
                    currentTickChanges.clear();
                }
                boolean changed = scanDiffsAndUpdateBbox(level, gt);
                if (changed) {
                    lastChangeTick = gt;
                }
                scanEntities(level);

                boolean targetOk = opIsOpen ? checkOpenState(level) : checkClosedState(level);
                if (targetOk && firstTargetReachedTick < 0) {
                    firstTargetReachedTick = gt;
                }
                if (!targetOk && firstTargetReachedTick >= 0) {
                    // Flickered out of target state; reset!
                    firstTargetReachedTick = -1;
                }

                boolean settled = (gt - lastChangeTick) >= settleTicks;
                boolean timedOut = elapsed >= maxOpTicks;
                if (videoRecording && !videoAborted) {
                    recordVideoTick(elapsed, targetOk, changed, gt);
                }

                if ((targetOk && settled) || timedOut) {
                    JsonObject cr = new JsonObject();
                    cr.addProperty("cycle", cycleIdx + 1);
                    cr.addProperty("op", opIsOpen ? "open" : "close");
                    cr.addProperty("pass", targetOk && !timedOut);
                    cr.addProperty("timed_out", timedOut);
                    cr.addProperty("elapsed_gt", elapsed);
                    cr.addProperty("target_gt", firstTargetReachedTick >= 0 ? (firstTargetReachedTick - opStartTick) : -1);
                    cr.addProperty("visible_gt", lastVisibleChangeTick >= opStartTick ? (lastVisibleChangeTick - opStartTick) : -1);
                    cr.addProperty("items_after", countContainerItems(level));
                    cr.addProperty("items_baseline", baselineItems);
                    if (!targetOk) {
                        cr.addProperty("fail_detail", opIsOpen ? diagnoseOpenState(level) : diagnoseClosedState(level));
                    }
                    if (opIsOpen) {
                        boolean wallOk = checkHallwaySeamless(level);
                        cr.addProperty("hallway_seamless_open", wallOk);
                        if (!wallOk) seamlessOpenValid = false;
                    } else {
                        boolean wallOk = checkHallwaySeamless(level);
                        cr.addProperty("hallway_seamless_closed", wallOk);
                        if (!wallOk) seamlessClosedValid = false;
                    }
                    cycleResults.add(cr);

                    opIsOpen = !opIsOpen;
                    opsInCycle++;
                    if (opsInCycle >= 2) {
                        if (videoRecording && modeIdx == 0 && cycleIdx == 0) {
                            finishVideoCapture();
                        }
                        opsInCycle = 0;
                        cycleIdx++;
                        if (cycleIdx >= cycles) {
                            recordModeResult(modes.get(modeIdx));
                            modeIdx++;
                            phase = Phase.START_MODE;
                        } else {
                            phase = Phase.TRIGGER_OP;
                        }
                    } else {
                        phase = Phase.TRIGGER_OP;
                    }
                }
            }
        } catch (Exception e) {
            LOGGER.error("[wrjudge] Error in onEndTick: {}", e.getMessage(), e);
            errors.add("onEndTick: " + e);
            finishAndHalt(server);
        }
    }

    private void setupMode(ServerLevel level, String mode, long gt) throws Exception {
        int offX = mode.contains("offset") ? 3 : 0;
        int offY = mode.contains("offset") ? 1 : 0;
        int offZ = mode.contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;

        scanMinX = baseX - 6;
        scanMinY = baseY - 6;
        scanMinZ = baseZ - 6;
        scanMaxX = baseX + dimX + 6;
        scanMaxY = baseY + dimY + 6;
        scanMaxZ = baseZ + dimZ + 6;

        // Clear arena (with extra margin)
        BlockState air = Blocks.AIR.defaultBlockState();
        for (int x = scanMinX - 4; x <= scanMaxX + 4; x++) {
            for (int y = scanMinY - 4; y <= scanMaxY + 4; y++) {
                for (int z = scanMinZ - 4; z <= scanMaxZ + 4; z++) {
                    BlockPos p = new BlockPos(x, y, z);
                    if (!level.getBlockState(p).isAir()) {
                        level.removeBlockEntity(p);
                        level.setBlock(p, air, 2 | 16 | 32 | 64);
                    }
                }
            }
        }

        // Kill existing non-player entities in arena
        AABB box = new AABB(scanMinX - 4, scanMinY - 4, scanMinZ - 4, scanMaxX + 5, scanMaxY + 5, scanMaxZ + 5);
        for (Entity ent : level.getEntities((Entity) null, box, e -> !(e instanceof Player))) {
            ent.discard();
        }

        // Reset per-mode stats
        hasCumBbox = false;
        droppedItemsMax = 0;
        nonItemEntitiesMax = 0;
        fallingBlocksMax = 0;
        flushViolations = 0;
        closedFenceGatesFound = 0;
        openFenceGatesInOpening = 0;
        seamlessOpenValid = true;
        seamlessClosedValid = true;
        excludedFromBbox.clear();
        wallPosSet.clear();
        prevStates.clear();
        repeaterPowered = false;

        HolderLookup<Block> blockLookup = level.holderLookup(Registries.BLOCK);

        // Place schematic blocks in two passes so onPlace checks (e.g. locked hoppers) see final neighbors
        JsonArray blocks = job.getAsJsonArray("blocks");
        List<Map.Entry<BlockPos, BlockState>> placedTargets = new ArrayList<>(blocks.size());
        for (JsonElement el : blocks) {
            JsonObject b = el.getAsJsonObject();
            int bx = baseX + b.get("x").getAsInt();
            int by = baseY + b.get("y").getAsInt();
            int bz = baseZ + b.get("z").getAsInt();
            String stateStr = b.get("state").getAsString();
            BlockPos pos = new BlockPos(bx, by, bz);
            BlockStateParser.BlockResult parsed = BlockStateParser.parseForBlock(blockLookup, stateStr, true);
            level.setBlock(pos, parsed.blockState(), 2 | 16 | 32 | 64);
            placedTargets.add(Map.entry(pos, parsed.blockState()));
        }
        // Pass 2: restore any block state that drifted during pass 1 onPlace + attach BlockEntities
        for (int i = 0; i < blocks.size(); i++) {
            JsonObject b = blocks.get(i).getAsJsonObject();
            BlockPos pos = placedTargets.get(i).getKey();
            BlockState target = placedTargets.get(i).getValue();
            if (!level.getBlockState(pos).equals(target)) {
                level.setBlock(pos, target, 2 | 16 | 32 | 64);
            }
            if (b.has("nbt") && !b.get("nbt").isJsonNull()) {
                String snbt = b.get("nbt").getAsString();
                if (!snbt.isBlank()) {
                    CompoundTag tag = TagParser.parseCompoundFully(snbt);
                    tag.putInt("x", pos.getX());
                    tag.putInt("y", pos.getY());
                    tag.putInt("z", pos.getZ());
                    BlockEntity be = BlockEntity.loadStatic(pos, target, tag, level.registryAccess());
                    if (be != null) {
                        level.setBlockEntity(be);
                    }
                }
            }
        }

        // Optional decorative/containment walls
        if (mode.contains("walled") && job.has("wall_blocks")) {
            for (JsonElement el : job.getAsJsonArray("wall_blocks")) {
                JsonObject b = el.getAsJsonObject();
                int bx = baseX + b.get("x").getAsInt();
                int by = baseY + b.get("y").getAsInt();
                int bz = baseZ + b.get("z").getAsInt();
                BlockPos pos = new BlockPos(bx, by, bz);
                BlockStateParser.BlockResult parsed = BlockStateParser.parseForBlock(blockLookup, b.get("state").getAsString(), false);
                level.setBlock(pos, parsed.blockState(), 2 | 16 | 32 | 64);
                wallPosSet.add(pos.asLong());
                excludedFromBbox.add(pos.asLong());
            }
        }

        // Input setup
        JsonObject inp = job.getAsJsonObject("input");
        inputType = inp.has("type") ? inp.get("type").getAsString() : "lever";
        JsonArray dp = inp.getAsJsonArray("device_pos");
        inputDevicePos = new BlockPos(baseX + dp.get(0).getAsInt(), baseY + dp.get(1).getAsInt(), baseZ + dp.get(2).getAsInt());
        inputDeviceStateStr = inp.get("device_state").getAsString();
        excludedFromBbox.add(inputDevicePos.asLong());

        if (inp.has("support_pos") && !inp.get("support_pos").isJsonNull()) {
            JsonArray sp = inp.getAsJsonArray("support_pos");
            inputSupportPos = new BlockPos(baseX + sp.get(0).getAsInt(), baseY + sp.get(1).getAsInt(), baseZ + sp.get(2).getAsInt());
            if (inp.has("exclude_support_from_bbox") && inp.get("exclude_support_from_bbox").getAsBoolean()) {
                excludedFromBbox.add(inputSupportPos.asLong());
            }
        } else {
            inputSupportPos = null;
        }

        boolean isRepeater = mode.contains("repeater");
        if (isRepeater && inp.has("repeater_pos") && !inp.get("repeater_pos").isJsonNull()) {
            JsonArray rp = inp.getAsJsonArray("repeater_pos");
            JsonArray drp = inp.getAsJsonArray("repeater_drive_pos");
            repeaterPos = new BlockPos(baseX + rp.get(0).getAsInt(), baseY + rp.get(1).getAsInt(), baseZ + rp.get(2).getAsInt());
            repeaterDrivePos = new BlockPos(baseX + drp.get(0).getAsInt(), baseY + drp.get(1).getAsInt(), baseZ + drp.get(2).getAsInt());
            repeaterStateStr = inp.get("repeater_state").getAsString();
            // Clear lever if placed at device_pos, place repeater + air driver
            level.setBlock(inputDevicePos, air, 2 | 16 | 32 | 64);
            BlockStateParser.BlockResult repParsed = BlockStateParser.parseForBlock(blockLookup, repeaterStateStr, false);
            BlockPos repSupport = repeaterPos.below();
            if (level.getBlockState(repSupport).isAir()) {
                level.setBlock(repSupport, Blocks.SMOOTH_STONE.defaultBlockState(), 2 | 16 | 32 | 64);
                excludedFromBbox.add(repSupport.asLong());
            }
            level.setBlock(repeaterPos, repParsed.blockState(), 2 | 16 | 32 | 64);
            level.setBlock(repeaterDrivePos, air, 2 | 16 | 32 | 64);
            excludedFromBbox.add(repeaterPos.asLong());
            excludedFromBbox.add(repeaterDrivePos.asLong());
        } else {
            BlockStateParser.BlockResult devParsed = BlockStateParser.parseForBlock(blockLookup, inputDeviceStateStr, false);
            level.setBlock(inputDevicePos, devParsed.blockState(), 2 | 16 | 32 | 64);
        }

        // Exclude opening cells from cumulative bbox (Door Rules Section 4.2 Exception 1 & 2)
        for (int x = baseX + openMinX; x <= baseX + openMaxX; x++) {
            for (int y = baseY + openMinY; y <= baseY + openMaxY; y++) {
                for (int z = baseZ + openMinZ; z <= baseZ + openMaxZ; z++) {
                    excludedFromBbox.add(BlockPos.asLong(x, y, z));
                }
            }
        }
    }

    private void triggerInput(ServerLevel level, boolean isRepeater) {
        if (isRepeater && repeaterDrivePos != null) {
            repeaterPowered = !repeaterPowered;
            BlockState driveState = repeaterPowered ? Blocks.REDSTONE_BLOCK.defaultBlockState() : Blocks.AIR.defaultBlockState();
            level.setBlock(repeaterDrivePos, driveState, 3);
        } else {
            BlockState st = level.getBlockState(inputDevicePos);
            if (st.getBlock() instanceof LeverBlock lever) {
                lever.pull(st, level, inputDevicePos, null);
            } else if (st.getBlock() instanceof ButtonBlock btn) {
                btn.press(st, level, inputDevicePos, null);
            } else {
                errors.add("Expected lever/button at " + inputDevicePos + " but got " + st);
            }
        }
    }

    private void snapshotAll(ServerLevel level) {
        prevStates.clear();
        for (int x = scanMinX; x <= scanMaxX; x++) {
            for (int y = scanMinY; y <= scanMaxY; y++) {
                for (int z = scanMinZ; z <= scanMaxZ; z++) {
                    BlockPos p = new BlockPos(x, y, z);
                    prevStates.put(p.asLong(), level.getBlockState(p));
                }
            }
        }
    }

    private boolean scanDiffsAndUpdateBbox(ServerLevel level, long gt) {
        boolean anyChanged = false;
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;

        for (int x = scanMinX; x <= scanMaxX; x++) {
            for (int y = scanMinY; y <= scanMaxY; y++) {
                for (int z = scanMinZ; z <= scanMaxZ; z++) {
                    BlockPos p = new BlockPos(x, y, z);
                    long key = p.asLong();
                    BlockState cur = level.getBlockState(p);
                    BlockState prev = prevStates.get(key);
                    if (prev == null || !prev.equals(cur)) {
                        anyChanged = true;
                        prevStates.put(key, cur);
                        if (isInHallway(x - baseX, y - baseY, z - baseZ)) {
                            lastVisibleChangeTick = gt;
                        }
                        if (videoRecording && !videoAborted && phase == Phase.WATCH_OP) {
                            int pid = videoPaletteId(cur);
                            int prevPid = prev == null ? 0 : videoPaletteId(prev);
                            if (pid != prevPid) {
                                currentTickChanges.add(new int[]{x - baseX, y - baseY, z - baseZ, pid});
                            }
                        }
                    }
                    if (!cur.isAir()) {
                        if (!excludedFromBbox.contains(key)) {
                            includeInBbox(x - baseX, y - baseY, z - baseZ);
                        }
                        if (z < baseZ && !excludedFromBbox.contains(key)) {
                            flushViolations++;
                        }
                        if (cur.getBlock() instanceof FenceGateBlock) {
                            boolean isOpen = cur.hasProperty(BlockStateProperties.OPEN) && cur.getValue(BlockStateProperties.OPEN);
                            if (!isOpen && isInHallway(x - baseX, y - baseY, z - baseZ)) {
                                closedFenceGatesFound++;
                            }
                        }
                    }
                }
            }
        }
        return anyChanged;
    }

    private void scanCumBboxAndFlush(ServerLevel level, boolean unused) {
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;
        for (int x = scanMinX; x <= scanMaxX; x++) {
            for (int y = scanMinY; y <= scanMaxY; y++) {
                for (int z = scanMinZ; z <= scanMaxZ; z++) {
                    BlockPos p = new BlockPos(x, y, z);
                    long key = p.asLong();
                    BlockState cur = level.getBlockState(p);
                    if (!cur.isAir() && !excludedFromBbox.contains(key)) {
                        includeInBbox(x - baseX, y - baseY, z - baseZ);
                        if (z < baseZ) {
                            flushViolations++;
                        }
                    }
                }
            }
        }
    }

    private void includeInBbox(int rx, int ry, int rz) {
        if (!hasCumBbox) {
            cumMinX = cumMaxX = rx;
            cumMinY = cumMaxY = ry;
            cumMinZ = cumMaxZ = rz;
            hasCumBbox = true;
        } else {
            if (rx < cumMinX) cumMinX = rx;
            if (rx > cumMaxX) cumMaxX = rx;
            if (ry < cumMinY) cumMinY = ry;
            if (ry > cumMaxY) cumMaxY = ry;
            if (rz < cumMinZ) cumMinZ = rz;
            if (rz > cumMaxZ) cumMaxZ = rz;
        }
    }

    private boolean isInHallway(int rx, int ry, int rz) {
        return rx >= hallMinX && rx <= hallMaxX && ry >= hallMinY && ry <= hallMaxY && rz >= hallMinZ && rz <= hallMaxZ;
    }

    private boolean checkOpenState(ServerLevel level) {
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;

        int openGates = 0;
        for (int rx = hallMinX; rx <= hallMaxX; rx++) {
            for (int ry = hallMinY; ry <= hallMaxY; ry++) {
                for (int rz = hallMinZ; rz <= hallMaxZ; rz++) {
                    BlockState st = level.getBlockState(new BlockPos(baseX + rx, baseY + ry, baseZ + rz));
                    if (st.isAir()) continue;
                    if (st.getBlock() instanceof FenceGateBlock && st.hasProperty(BlockStateProperties.OPEN) && st.getValue(BlockStateProperties.OPEN)) {
                        openGates++;
                        continue;
                    }
                    return false;
                }
            }
        }
        if (openGates > openFenceGatesInOpening) openFenceGatesInOpening = openGates;
        return true;
    }

    private boolean checkClosedState(ServerLevel level) {
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;

        for (int rx = openMinX; rx <= openMaxX; rx++) {
            for (int ry = openMinY; ry <= openMaxY; ry++) {
                for (int rz = openMinZ; rz <= openMaxZ; rz++) {
                    BlockState st = level.getBlockState(new BlockPos(baseX + rx, baseY + ry, baseZ + rz));
                    if (st.isAir()) return false;
                    if (st.getBlock() instanceof FenceGateBlock) return false;
                    if (st.is(Blocks.MOVING_PISTON) || st.is(Blocks.PISTON_HEAD)) return false;
                }
            }
        }
        return true;
    }

    private String diagnoseOpenState(ServerLevel level) {
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX, baseY = oy + offY, baseZ = oz + offZ;
        int bad = 0;
        String first = "";
        for (int rx = hallMinX; rx <= hallMaxX; rx++) {
            for (int ry = hallMinY; ry <= hallMaxY; ry++) {
                for (int rz = hallMinZ; rz <= hallMaxZ; rz++) {
                    BlockState st = level.getBlockState(new BlockPos(baseX + rx, baseY + ry, baseZ + rz));
                    if (st.isAir()) continue;
                    if (st.getBlock() instanceof FenceGateBlock && st.hasProperty(BlockStateProperties.OPEN) && st.getValue(BlockStateProperties.OPEN)) continue;
                    bad++;
                    if (first.isEmpty()) first = "(" + rx + "," + ry + "," + rz + ")=" + st;
                }
            }
        }
        return bad + " bad cells, first=" + first;
    }

    private String diagnoseClosedState(ServerLevel level) {
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX, baseY = oy + offY, baseZ = oz + offZ;
        int bad = 0;
        String first = "";
        for (int rx = openMinX; rx <= openMaxX; rx++) {
            for (int ry = openMinY; ry <= openMaxY; ry++) {
                for (int rz = openMinZ; rz <= openMaxZ; rz++) {
                    BlockState st = level.getBlockState(new BlockPos(baseX + rx, baseY + ry, baseZ + rz));
                    if (st.isAir() || st.getBlock() instanceof FenceGateBlock || st.is(Blocks.MOVING_PISTON) || st.is(Blocks.PISTON_HEAD)) {
                        bad++;
                        if (first.isEmpty()) first = "(" + rx + "," + ry + "," + rz + ")=" + st;
                    }
                }
            }
        }
        return bad + " bad cells, first=" + first;
    }

    private boolean checkHallwaySeamless(ServerLevel level) {
        // Check perimeter ring around hallway (1 block outside hallMinX..hallMaxX, hallMinY..hallMaxY along hallMinZ..hallMaxZ)
        int offX = modes.get(modeIdx).contains("offset") ? 3 : 0;
        int offY = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int offZ = modes.get(modeIdx).contains("offset") ? 1 : 0;
        int baseX = ox + offX;
        int baseY = oy + offY;
        int baseZ = oz + offZ;

        for (int rz = hallMinZ; rz <= hallMaxZ; rz++) {
            for (int rx = hallMinX; rx <= hallMaxX; rx++) {
                if (!isSolidDecorativeOrOpaque(level.getBlockState(new BlockPos(baseX + rx, baseY + hallMinY - 1, baseZ + rz)))) return false;
                if (!isSolidDecorativeOrOpaque(level.getBlockState(new BlockPos(baseX + rx, baseY + hallMaxY + 1, baseZ + rz)))) return false;
            }
            for (int ry = hallMinY; ry <= hallMaxY; ry++) {
                if (!isSolidDecorativeOrOpaque(level.getBlockState(new BlockPos(baseX + hallMinX - 1, baseY + ry, baseZ + rz)))) return false;
                if (!isSolidDecorativeOrOpaque(level.getBlockState(new BlockPos(baseX + hallMaxX + 1, baseY + ry, baseZ + rz)))) return false;
            }
        }
        return true;
    }

    private boolean isSolidDecorativeOrOpaque(BlockState st) {
        if (st.isAir()) return false;
        Block b = st.getBlock();
        if (b instanceof PistonBaseBlock || b instanceof PistonHeadBlock || b instanceof MovingPistonBlock) return false;
        if (st.is(Blocks.REDSTONE_WIRE) || b instanceof DiodeBlock || b instanceof ObserverBlock || b instanceof SlimeBlock || b instanceof HoneyBlock) return false;
        return st.isSolidRender();
    }

    private void scanEntities(ServerLevel level) {
        AABB box = new AABB(scanMinX, scanMinY, scanMinZ, scanMaxX + 1, scanMaxY + 1, scanMaxZ + 1);
        int items = 0, falling = 0, other = 0;
        for (Entity e : level.getEntities((Entity) null, box, ent -> !(ent instanceof Player))) {
            if (e instanceof ItemEntity) items++;
            else if (e instanceof FallingBlockEntity) falling++;
            else other++;
        }
        if (items > droppedItemsMax) droppedItemsMax = items;
        if (falling > fallingBlocksMax) fallingBlocksMax = falling;
        if (other > nonItemEntitiesMax) nonItemEntitiesMax = other;
    }

    private int countContainerItems(ServerLevel level) {
        int total = 0;
        for (int x = scanMinX; x <= scanMaxX; x++) {
            for (int y = scanMinY; y <= scanMaxY; y++) {
                for (int z = scanMinZ; z <= scanMaxZ; z++) {
                    BlockEntity be = level.getBlockEntity(new BlockPos(x, y, z));
                    if (be instanceof Container c) {
                        for (int i = 0; i < c.getContainerSize(); i++) {
                            ItemStack st = c.getItem(i);
                            if (!st.isEmpty()) total += st.getCount();
                        }
                    }
                }
            }
        }
        return total;
    }

    private void recordModeResult(String mode) {
        JsonObject mr = new JsonObject();
        mr.addProperty("mode", mode);
        mr.addProperty("initial_closed_valid", initialClosedValid);
        mr.addProperty("initial_state_valid", initialStateValid);
        mr.addProperty("initial_state", !initialStateValid ? "invalid" : (startedOpen ? "open" : "closed"));
        mr.addProperty("baseline_items", baselineItems);
        mr.addProperty("dropped_items_max", droppedItemsMax);
        mr.addProperty("falling_blocks_max", fallingBlocksMax);
        mr.addProperty("other_entities_max", nonItemEntitiesMax);
        mr.addProperty("flush_violations_z_neg", flushViolations);
        mr.addProperty("closed_fence_gates", closedFenceGatesFound);
        mr.addProperty("open_fence_gates_in_opening", openFenceGatesInOpening);
        mr.addProperty("hallway_seamless_open", seamlessOpenValid);
        mr.addProperty("hallway_seamless_closed", seamlessClosedValid);

        if (hasCumBbox) {
            int w = cumMaxX - cumMinX + 1;
            int h = cumMaxY - cumMinY + 1;
            int d = cumMaxZ - cumMinZ + 1;
            JsonObject bb = new JsonObject();
            bb.add("min", toJsonArr(cumMinX, cumMinY, cumMinZ));
            bb.add("max", toJsonArr(cumMaxX, cumMaxY, cumMaxZ));
            bb.add("size", toJsonArr(w, h, d));
            bb.addProperty("volume", w * h * d);
            mr.add("cumulative_bbox", bb);
        }

        JsonArray arr = new JsonArray();
        boolean allPass = initialClosedValid && droppedItemsMax == 0 && closedFenceGatesFound == 0;
        long maxOpenGt = -1, maxCloseGt = -1, maxOpenVisGt = -1, maxCloseVisGt = -1;
        for (JsonObject cr : cycleResults) {
            arr.add(cr);
            if (!cr.get("pass").getAsBoolean()) allPass = false;
            if (cr.get("items_after").getAsInt() != baselineItems) allPass = false;
            long tgt = cr.get("target_gt").getAsLong();
            long vis = cr.get("visible_gt").getAsLong();
            if ("open".equals(cr.get("op").getAsString())) {
                if (tgt > maxOpenGt) maxOpenGt = tgt;
                if (vis > maxOpenVisGt) maxOpenVisGt = vis;
            } else {
                if (tgt > maxCloseGt) maxCloseGt = tgt;
                if (vis > maxCloseVisGt) maxCloseVisGt = vis;
            }
        }
        mr.addProperty("pass", allPass);
        mr.addProperty("opening_gt", maxOpenGt);
        mr.addProperty("opening_visible_gt", maxOpenVisGt);
        mr.addProperty("closing_gt", maxCloseGt);
        mr.addProperty("closing_visible_gt", maxCloseVisGt);
        mr.add("cycles", arr);
        modeResults.add(mr);
    }

    private static JsonArray toJsonArr(int a, int b, int c) {
        JsonArray arr = new JsonArray();
        arr.add(a); arr.add(b); arr.add(c);
        return arr;
    }

    private int videoPaletteId(BlockState st) {
        if (st == null || st.isAir()) return 0;
        String name = BuiltInRegistries.BLOCK.getKey(st.getBlock()).getPath();
        boolean lit = false;
        if (st.hasProperty(BlockStateProperties.POWER) && st.getValue(BlockStateProperties.POWER) > 0) lit = true;
        else if (st.hasProperty(BlockStateProperties.POWERED) && st.getValue(BlockStateProperties.POWERED)) lit = true;
        else if (st.hasProperty(BlockStateProperties.LIT) && st.getValue(BlockStateProperties.LIT)) lit = true;
        String key = lit ? (name + "_on") : name;
        return videoPaletteIndex.computeIfAbsent(key, k -> {
            int idx = videoPalette.size();
            videoPalette.add(k);
            return idx;
        });
    }

    private void startVideoCapture(ServerLevel level) {
        videoPaletteIndex.clear();
        videoPalette.clear();
        videoInitial.clear();
        videoFrames.clear();
        videoPaletteIndex.put("air", 0);
        videoPalette.add("air");
        videoRecording = true;
        videoAborted = false;
        videoWritten = false;
        videoSkipReason = null;
        videoActiveTicks = 0;
        videoHoldTicks = 0;

        int baseX = ox, baseY = oy, baseZ = oz;
        for (int x = scanMinX; x <= scanMaxX; x++) {
            for (int y = scanMinY; y <= scanMaxY; y++) {
                for (int z = scanMinZ; z <= scanMaxZ; z++) {
                    BlockState st = level.getBlockState(new BlockPos(x, y, z));
                    int pid = videoPaletteId(st);
                    if (pid != 0) {
                        videoInitial.add(new int[]{x - baseX, y - baseY, z - baseZ, pid});
                    }
                }
            }
        }
    }

    private void recordVideoTick(long elapsed, boolean targetOk, boolean changed, long gt) {
        long idle = gt - lastChangeTick;
        if (targetOk && idle > 12) {
            return; // Trim long settle tail after brief hold
        }
        if (targetOk && idle > 0) {
            videoHoldTicks++;
        } else {
            videoActiveTicks++;
        }
        if (videoActiveTicks > maxVideoTicks) {
            videoAborted = true;
            videoRecording = false;
            videoFrames.clear();
            videoInitial.clear();
            videoSkipReason = String.format(Locale.ROOT,
                    "Cycle exceeded %d gt (%.1f s) video limit", maxVideoTicks, maxVideoTicks / 20.0);
            LOGGER.info("[wrjudge] Video capture skipped: {}", videoSkipReason);
            return;
        }
        JsonObject fr = new JsonObject();
        fr.addProperty("op", opIsOpen ? "open" : "close");
        fr.addProperty("op_gt", elapsed);
        fr.addProperty("settled", targetOk && idle > 0);
        JsonArray ch = new JsonArray();
        for (int[] c : currentTickChanges) {
            JsonArray e = new JsonArray();
            e.add(c[0]); e.add(c[1]); e.add(c[2]); e.add(c[3]);
            ch.add(e);
        }
        fr.add("c", ch);
        videoFrames.add(fr);
    }

    private void finishVideoCapture() {
        videoRecording = false;
        if (videoAborted || videoTracePath == null) return;
        try {
            JsonObject trace = new JsonObject();
            trace.add("dimensions", toJsonArr(dimX, dimY, dimZ));
            JsonObject opObj = new JsonObject();
            opObj.add("min", toJsonArr(openMinX, openMinY, openMinZ));
            opObj.add("max", toJsonArr(openMaxX, openMaxY, openMaxZ));
            trace.add("opening", opObj);
            trace.addProperty("initial_state", startedOpen ? "open" : "closed");
            trace.addProperty("active_ticks", videoActiveTicks);
            trace.addProperty("frame_count", videoFrames.size());

            JsonArray pal = new JsonArray();
            for (String s : videoPalette) pal.add(s);
            trace.add("palette", pal);

            JsonArray initArr = new JsonArray();
            for (int[] b : videoInitial) {
                JsonArray e = new JsonArray();
                e.add(b[0]); e.add(b[1]); e.add(b[2]); e.add(b[3]);
                initArr.add(e);
            }
            trace.add("initial", initArr);

            JsonArray fArr = new JsonArray();
            for (JsonObject fr : videoFrames) fArr.add(fr);
            trace.add("frames", fArr);

            if (videoTracePath.getParent() != null) {
                Files.createDirectories(videoTracePath.getParent());
            }
            Files.writeString(videoTracePath, GSON.toJson(trace), StandardCharsets.UTF_8);
            videoWritten = true;
            LOGGER.info("[wrjudge] Wrote video trace ({} frames, {} active gt) to {}",
                    videoFrames.size(), videoActiveTicks, videoTracePath);
        } catch (Exception e) {
            LOGGER.error("[wrjudge] Failed writing video trace: {}", e.getMessage(), e);
            videoSkipReason = "Failed writing video trace: " + e.getMessage();
        } finally {
            videoFrames.clear();
            videoInitial.clear();
        }
    }

    private void finishAndHalt(MinecraftServer server) {
        phase = Phase.DONE;
        active = false;
        try {
            JsonObject out = new JsonObject();
            out.addProperty("mc_version", "26.4");
            out.addProperty("ok", errors.isEmpty() && !modeResults.isEmpty() && modeResults.stream().allMatch(m -> m.get("pass").getAsBoolean()));
            JsonArray mArr = new JsonArray();
            for (JsonObject m : modeResults) mArr.add(m);
            out.add("modes", mArr);
            JsonArray eArr = new JsonArray();
            for (String e : errors) eArr.add(e);
            out.add("errors", eArr);
            out.addProperty("video_trace_written", videoWritten);
            if (videoSkipReason != null) {
                out.addProperty("video_skip_reason", videoSkipReason);
            }

            if (resultPath.getParent() != null) {
                Files.createDirectories(resultPath.getParent());
            }
            Files.writeString(resultPath, GSON.toJson(out), StandardCharsets.UTF_8);
            LOGGER.info("[wrjudge] Wrote result to {}", resultPath);
        } catch (Exception e) {
            LOGGER.error("[wrjudge] Failed writing result: {}", e.getMessage(), e);
        }
        server.halt(false);
    }
}

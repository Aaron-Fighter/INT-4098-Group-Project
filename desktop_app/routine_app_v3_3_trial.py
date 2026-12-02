"""Monitor AIM and confirm deliveries using the receiving sensor and AI Vision."""
import io
import json
import math
import os
import queue
import re
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from tkinter import ttk, messagebox



VERSION = 'AIM Onboard Transport | Automatic Scoring'
AIM_PROJECT = 'INT4098.aimpython'
DEFAULT_REWARD_GOAL = 3
MAX_REWARD_GOAL = 20
TELEMETRY_STALE_SECONDS = 3
CAMERA_REFRESH_SECONDS = 0.16
CAMERA_STALE_SECONDS = 3
ZONE_STALE_SECONDS = 2.5
DELIVERY_VISION_GAP_SECONDS = 1.25
BARREL_BOX_TOLERANCE_PX = 8
BARREL_MIN_SCORE = 70
BARREL_HELD_MIN_Y = 160
COLOR_HOLD_MIN_REPORTS = 3
COLOR_HOLD_STILL_SECONDS = 0.3
COLOR_HOLD_GAP_SECONDS = 0.45
RELEASE_EVIDENCE_SECONDS = 20
RETREAT_DISTANCE_MM = 20
# Project_03 docks at an aligned Tag 0 and commands a 50 mm retreat.
DROPOFF_TAG_MIN_WIDTH = 60
DROPOFF_TAG_ALIGNMENT_DEG = 8
DROPOFF_RETREAT_MIN_MM = 27
# Color evidence alone also needs a retreat beyond the former 30 mm pickup check.
COLOR_DROPOFF_RETREAT_MIN_MM = 35
DROPOFF_RETREAT_MAX_MM = 80
DROPOFF_RETREAT_SIDE_TOLERANCE_MM = 22
DROPOFF_RETREAT_HEADING_TOLERANCE_DEG = 20
REWARD_ACK_SECONDS = 7
SERIAL_LINE_LIMIT = 96

# The firmware flags and the tag type below match the bundled VEX WebSocket SDK.
MOVE_ACTIVE = 1 << 1
TURN_ACTIVE = 1 << 4
WHEELS_MOVING = 1 << 5
PROGRAM_ACTIVE = 1 << 10
COLOR_OBJECT = 1 << 0
# Colordesc slot 1 is BLUEBARREL in INT4098.aimpython.
BLUE_BARREL_COLOR_ID = 1
MODEL_OBJECT = 1 << 2
TAG_OBJECT = 1 << 3

# Project_03 reserves an unused screen row for phase reports in ws_status.
AIM_DELIVERY_STATUS_ROW = '8'


class AIMDeliveryPhase(Enum):
    RUNNING = '2'
    UNLOADING = '5'
    PLACED = '8'
    STOPPED = '11'


AIM_DELIVERY_PHASES = {phase.value: phase for phase in AIMDeliveryPhase}
AIM_DELIVERY_MESSAGES = {
    AIMDeliveryPhase.UNLOADING: 'AIM started unloading at Tag 0.',
    AIMDeliveryPhase.PLACED: 'AIM confirmed unloading and retreat.',
    AIMDeliveryPhase.STOPPED: 'AIM stopped. Check its screen before retrying.',
}


@dataclass(frozen=True)
class VisionBox:
    x: int
    y: int
    width: int
    height: int

    @property
    def center_x(self):
        return self.x + self.width // 2

    @property
    def center_y(self):
        return self.y + self.height // 2

    @property
    def bottom(self):
        return self.y + self.height

    def contains_center(self, other):
        return (self.x <= other.center_x <= self.x + self.width
                and self.y <= other.center_y <= self.bottom)

    def close_to(self, other):
        return (abs(self.x - other.x) <= BARREL_BOX_TOLERANCE_PX
                and abs(self.y - other.y) <= BARREL_BOX_TOLERANCE_PX
                and abs(self.width - other.width) <= BARREL_BOX_TOLERANCE_PX
                and abs(self.height - other.height) <= BARREL_BOX_TOLERANCE_PX)


@dataclass(frozen=True)
class BlueBarrelBox(VisionBox):
    score: int

    @property
    def held(self):
        # Match the holding region from the bundled SDK's has_blue_barrel().
        return 120 < self.x + self.width / 2 < 200 and self.y > BARREL_HELD_MIN_Y


@dataclass(frozen=True)
class AIMStatus:
    program_active: bool
    moving: bool
    turning: bool
    battery: int | None
    tags: tuple
    position: tuple[float, float] | None
    blue_barrels: tuple[BlueBarrelBox, ...] | None = None
    delivery_phase: AIMDeliveryPhase | None = None
    heading: float | None = None
    aligned_at_dropoff: bool = False
    blue_patches: tuple[VisionBox, ...] = ()


def aligned_dropoff_tag(item):
    if item.get('type') != TAG_OBJECT or type(item.get('id')) is not int or item['id'] != 0:
        return False
    x, y, width, height = (item.get(key) for key in ('originx', 'originy', 'width', 'height'))
    if any(type(value) is not int for value in (x, y, width, height)):
        return False
    if not (0 <= x < 320 and 0 <= y < 240 and DROPOFF_TAG_MIN_WIDTH <= width <= 320 and 0 < height <= 240):
        return False
    return abs(vision_bearing(x + width // 2, y + height // 2)) <= DROPOFF_TAG_ALIGNMENT_DEG


def vision_bearing(cx, cy):
    # Match the camera bearing calculation used by the bundled VEX WebSocket library.
    return (-34.656 + cx * 0.22539 + cy * 0.011526 - cx * cx * 0.000042011
            + cx * cy * 0.000010433 - cy * cy * 0.00007073)


def vision_box_values(item):
    values = tuple(item.get(name) for name in ('originx', 'originy', 'width', 'height'))
    if any(type(value) is not int for value in values):
        return None
    x, y, width, height = values
    if not (0 <= x < 320 and 0 <= y < 240 and 0 < width <= 320 and 0 < height <= 240):
        return None
    return values


def parse_aim_vision(vision):
    if not isinstance(vision, dict) or not isinstance(vision.get('objects'), dict):
        return (), None, False, ()
    objects = vision['objects']
    items, count = objects.get('items'), objects.get('count')
    if not isinstance(items, list) or type(count) is not int or count < 0:
        return (), None, False, ()
    seen = [item for item in items[:count] if isinstance(item, dict)]
    aligned_at_dropoff = any(aligned_dropoff_tag(item) for item in seen)
    tags = tuple(sorted({item['id'] for item in seen if item.get('type') == TAG_OBJECT
                         and type(item.get('id')) is int and 0 <= item['id'] <= 4}))
    classnames = vision.get('classnames')
    names = classnames.get('items') if isinstance(classnames, dict) else None
    if not isinstance(names, list) or len(seen) != count:
        return tags, None, aligned_at_dropoff, ()
    # Object ids index the class-name table in the VEX WebSocket SDK.
    blue_ids = set()
    other_ids = set()
    for index, label in enumerate(names):
        if isinstance(label, dict):
            name = label.get('name')
            if name == 'BlueBarrel':
                blue_ids.add(index)
            elif name in ('OrangeBarrel', 'SportsBall'):
                other_ids.add(index)
    if not blue_ids:
        return tags, None, aligned_at_dropoff, ()

    barrels = []
    blue_patches = []
    other_cargo = []
    for item in seen:
        kind, object_id = item.get('type'), item.get('id')
        if type(kind) is not int or type(object_id) is not int:
            continue
        if kind == COLOR_OBJECT and object_id == BLUE_BARREL_COLOR_ID:
            values = vision_box_values(item)
            if values is not None:
                box = VisionBox(*values)
                if box.x + box.width <= 320 and box.bottom <= 240:
                    blue_patches.append(box)
        elif kind == MODEL_OBJECT and object_id in blue_ids:
            values, score = vision_box_values(item), item.get('score')
            if values is None or type(score) is not int or not 0 <= score <= 100:
                return tags, None, aligned_at_dropoff, ()
            barrels.append(BlueBarrelBox(*values, score))
        elif kind == MODEL_OBJECT and object_id in other_ids:
            values, score = vision_box_values(item), item.get('score')
            if values is not None and type(score) is int and 60 <= score <= 100:
                other_cargo.append(VisionBox(*values))
    usable_patches = tuple(box for box in blue_patches
                           if not any(cargo.contains_center(box) for cargo in other_cargo))
    return tags, tuple(barrels), aligned_at_dropoff, usable_patches


def parse_aim_status(packet):
    try:
        robot = packet['robot']
        raw_flags = robot['flags']
        if isinstance(raw_flags, str):
            flags = int(raw_flags, 16)
        elif type(raw_flags) is int:
            flags = raw_flags
        else:
            raise ValueError('Unsupported flags type')
        if not 0 <= flags <= 0xffffffff:
            raise ValueError('Flags out of range')
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError('AIM status did not include usable motion flags.') from error
    tags, blue_barrels, aligned_at_dropoff, blue_patches = parse_aim_vision(packet.get('aivision'))
    battery = robot.get('battery')
    if not isinstance(battery, int) or not 0 <= battery <= 100:
        battery = None
    try:
        x, y = float(robot['robot_x']), float(robot['robot_y'])
        position = (x, y) if math.isfinite(x) and math.isfinite(y) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        position = None
    try:
        heading = float(robot.get('heading'))
        heading = heading % 360 if math.isfinite(heading) else None
    except (TypeError, ValueError, OverflowError):
        heading = None
    screen = robot.get('screen')
    delivery_phase = None
    if isinstance(screen, dict) and str(screen.get('row')) == AIM_DELIVERY_STATUS_ROW:
        delivery_phase = AIM_DELIVERY_PHASES.get(str(screen.get('column')))
    return AIMStatus(bool(flags & PROGRAM_ACTIVE), bool(flags & (MOVE_ACTIVE | WHEELS_MOVING)),
                     bool(flags & TURN_ACTIVE), battery, tags, position, blue_barrels, delivery_phase,
                     heading, aligned_at_dropoff, blue_patches)


class DropoffRetreat:
    """Recognize the backwards move from a stationary, loaded AIM at Tag 0."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.origin = None
        self.saw_reverse = False
        self.confirmed = False
        self.retreat_mm = 0.0

    def observe(self, state, sampled_at, loaded):
        if state.position is None or state.heading is None:
            return False
        busy = state.moving or state.turning
        if not self.saw_reverse and state.aligned_at_dropoff and loaded and not busy:
            self.origin = sampled_at, state.position, state.heading
            return False
        if self.origin is None:
            return False
        docked_at, (x, y), heading = self.origin
        angle = math.radians(heading)
        dx, dy = state.position[0] - x, state.position[1] - y
        # In the VEX frame, positive Y is forward when the heading is zero.
        backward = -dx * math.sin(angle) - dy * math.cos(angle)
        sideways = dx * math.cos(angle) - dy * math.sin(angle)
        heading_change = abs((state.heading - heading + 180) % 360 - 180)
        if (sampled_at - docked_at > RELEASE_EVIDENCE_SECONDS
                or backward < -DROPOFF_RETREAT_MIN_MM / 2
                or backward > DROPOFF_RETREAT_MAX_MM
                or abs(sideways) > DROPOFF_RETREAT_SIDE_TOLERANCE_MM
                or heading_change > DROPOFF_RETREAT_HEADING_TOLERANCE_DEG):
            self.reset()
            return False
        if state.moving and backward >= 8:
            self.saw_reverse = True
        completed_retreat = self.saw_reverse and not busy and backward >= DROPOFF_RETREAT_MIN_MM
        if completed_retreat:
            self.confirmed = True
            self.retreat_mm = backward
        return completed_retreat


def cropped_blue_at_kicker(box):
    # Match the cropped blue top used by the on-board pickup confirmation.
    return (128 <= box.width <= 288 and box.height >= 24 and box.bottom >= 232
            and abs(vision_bearing(box.center_x, box.center_y)) <= 8)


def released_blue_patch(box, held):
    return (28 <= box.width <= min(160, held.width * 0.85)
            and box.width * 0.30 <= box.height <= box.width * 0.85
            and box.center_y >= 55 and box.bottom <= held.bottom - 12
            and abs(box.center_x - held.center_x) <= 36)


class DeliveryConfirmation:
    """Require a released blue barrel, receiving-area occupancy and unloading evidence."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.last_sample_at = None
        self.held_at = None
        self.held_box = None
        self.held_position = None
        self.color_hold = None
        self.moved_after_hold = False
        self.unloading_at = None
        self.dropoff_retreat = DropoffRetreat()
        self.wait_reason = 'Waiting for a fresh AIM vision report.'

    def clear_placement(self):
        self.unloading_at = None
        if self.dropoff_retreat.confirmed:
            self.dropoff_retreat.reset()

    def wait(self, reason):
        self.wait_reason = reason
        return False

    def observe_color_hold(self, crops, sampled_at):
        if len(crops) != 1:
            if crops:
                self.color_hold = None
            return None
        box = crops[0]
        reference, started_at, last_report_at, reports = (
            self.color_hold or (box, sampled_at, sampled_at, 0)
        )
        if sampled_at - last_report_at > COLOR_HOLD_GAP_SECONDS or not box.close_to(reference):
            reference, started_at, reports = box, sampled_at, 0
        reports += 1
        self.color_hold = (reference, started_at, sampled_at, reports)
        if reports >= COLOR_HOLD_MIN_REPORTS and sampled_at - started_at >= COLOR_HOLD_STILL_SECONDS:
            return box
        return None

    def observe(self, sample, occupied):
        if sample is None:
            return self.wait('Waiting for fresh AIM vision data over Wi-Fi.')
        sampled_at, state = sample
        if self.last_sample_at is not None and sampled_at <= self.last_sample_at:
            return False
        self.last_sample_at = sampled_at

        phase = state.delivery_phase
        if phase is AIMDeliveryPhase.STOPPED:
            self.reset()
            self.last_sample_at = sampled_at
            self.wait_reason = 'AIM stopped before confirming the delivery.'
            return False
        if phase is AIMDeliveryPhase.RUNNING:
            self.unloading_at = None
        elif phase is AIMDeliveryPhase.UNLOADING:
            self.unloading_at = sampled_at

        if state.moving and self.held_at is not None:
            self.moved_after_hold = True
        barrels = state.blue_barrels
        busy = state.moving or state.turning
        hold_age = sampled_at - self.held_at if self.held_at is not None else math.inf
        recent_hold = hold_age <= RELEASE_EVIDENCE_SECONDS
        model_held = next((barrel for barrel in barrels or () if barrel.held), None)
        crops = [box for box in state.blue_patches if cropped_blue_at_kicker(box)]
        color_held = self.observe_color_hold(crops, sampled_at)
        held = model_held or color_held
        backed_away = self.dropoff_retreat.observe(
            state, sampled_at, held is not None or hold_age <= DELIVERY_VISION_GAP_SECONDS,
        )
        if barrels is None:
            return self.wait('AIM has not reported usable blue-barrel vision data.')
        if held is not None:
            # Keep the stationary holding reference across the brief heading corrections in a retreat.
            if not busy or not recent_hold:
                self.held_box = held
                self.held_position = state.position
                self.moved_after_hold = False
            self.held_at = sampled_at
            return self.wait('AIM still sees the blue barrel at its kicker.')
        if crops:
            return self.wait('Checking the blue barrel at AIM\'s kicker.')
        if busy:
            return self.wait('Waiting for AIM to stop moving and turning.')
        if not occupied:
            return False
        if not barrels and not state.blue_patches:
            return self.wait('AI Vision does not currently detect a blue barrel.')
        if len(barrels) > 1:
            return self.wait('Waiting for one clearly detected blue barrel.')
        if not recent_hold:
            return self.wait('Waiting for a recent view of AIM holding the blue barrel.')

        model_barrel = barrels[0] if barrels and barrels[0].score >= BARREL_MIN_SCORE else None
        placed_patches = [box for box in state.blue_patches
                          if released_blue_patch(box, self.held_box)
                          and (model_barrel is None or model_barrel.contains_center(box))]
        # Keep following the same color box when the model label comes and goes.
        barrel = placed_patches[0] if len(placed_patches) == 1 else model_barrel
        if barrel is None:
            return self.wait('Waiting for one clearly detected blue barrel.')
        position_changed = (self.held_position is not None and state.position is not None
                            and math.dist(self.held_position, state.position) >= RETREAT_DISTANCE_MM)
        if not (position_changed or self.moved_after_hold):
            return self.wait('Waiting for movement away from the unloading position.')
        if barrel.close_to(self.held_box):
            return self.wait('Waiting for a clearly separated blue barrel in the camera.')
        reported_placement = (
            phase is AIMDeliveryPhase.PLACED
            and self.unloading_at is not None
            and sampled_at - self.unloading_at <= RELEASE_EVIDENCE_SECONDS
        )
        model_proof = isinstance(self.held_box, BlueBarrelBox) and model_barrel is not None
        verified_retreat = backed_away and (
            model_proof or self.dropoff_retreat.retreat_mm >= COLOR_DROPOFF_RETREAT_MIN_MM
        )
        if not (reported_placement or verified_retreat):
            if phase in (AIMDeliveryPhase.UNLOADING, AIMDeliveryPhase.PLACED):
                self.wait_reason = 'Waiting for AIM to confirm unloading for this delivery.'
            elif state.position is None or state.heading is None:
                self.wait_reason = 'Waiting for usable AIM position and heading data.'
            elif self.dropoff_retreat.origin is None:
                self.wait_reason = 'Waiting for AIM to stop at Tag 0 while holding the blue barrel.'
            else:
                self.wait_reason = 'Waiting for AIM to complete its backwards move away from Tag 0.'
            return False
        self.wait_reason = 'Blue barrel release and receiving-area occupancy verified.'
        return True


class LatestSample:
    def __init__(self):
        self.lock = threading.Lock()
        self.sample = None

    def publish(self, value):
        with self.lock:
            self.sample = (time.monotonic(), value)

    def read(self, newer_than=0):
        with self.lock:
            sample = self.sample
        if sample is not None and sample[0] > newer_than:
            return sample
        return None


class AIMMonitor:
    """Observe AIM's status and camera sockets without opening its command socket."""

    def __init__(self, host):
        self.host = host
        self.status = LatestSample()
        self.frames = LatestSample()
        self.done = threading.Event()
        self.camera_enabled = threading.Event()
        self.camera_thread = None

    def start(self):
        threading.Thread(target=self.read_status, name='AIM status', daemon=True).start()

    def set_camera(self, enabled):
        if enabled:
            self.camera_enabled.set()
            if self.camera_thread is None or not self.camera_thread.is_alive():
                self.camera_thread = threading.Thread(target=self.read_camera, name='AIM camera', daemon=True)
                self.camera_thread.start()
        else:
            self.camera_enabled.clear()

    def close(self):
        self.done.set()
        self.camera_enabled.clear()

    def read_status(self):
        from websocket import WebSocketException, create_connection

        while not self.done.is_set():
            try:
                connection = create_connection(f'ws://{self.host}/ws_status', timeout=1.5,
                                               http_no_proxy=['*'])
                try:
                    while not self.done.is_set():
                        connection.send_binary(b'\x01')
                        self.status.publish(parse_aim_status(json.loads(connection.recv())))
                        self.done.wait(0.2)
                finally:
                    connection.close(timeout=0)
            except (OSError, WebSocketException, ValueError, TypeError):
                self.done.wait(1)

    def read_camera(self):
        from websocket import WebSocketException, create_connection

        while not self.done.is_set():
            if not self.camera_enabled.wait(0.2):
                continue
            if self.done.is_set():
                break
            try:
                connection = create_connection(f'ws://{self.host}/ws_img', timeout=1.5,
                                               http_no_proxy=['*'])
                try:
                    if not self.camera_enabled.is_set() or self.done.is_set():
                        continue
                    connection.send_binary(b'\x01')
                    last_frame = 0
                    while self.camera_enabled.is_set() and not self.done.is_set():
                        frame = connection.recv()
                        now = time.monotonic()
                        if (isinstance(frame, bytes) and frame.startswith(b'\xff\xd8')
                                and len(frame) <= 512 * 1024 and now - last_frame >= CAMERA_REFRESH_SECONDS):
                            self.frames.publish(frame)
                            last_frame = now
                    connection.send_binary(b'\x00')
                finally:
                    connection.close(timeout=0)
            except (OSError, WebSocketException, ValueError):
                self.done.wait(1)


class RewardState(Enum):
    READY = auto()
    WAITING = auto()
    RETRY = auto()
    CONFIRMED = auto()
    CHECK_BOX = auto()


class ZoneState(Enum):
    UNKNOWN = 'UNKNOWN'
    CLEAR = 'CLEAR'
    OCCUPIED = 'OCCUPIED'


class BoardState(Enum):
    OFFLINE = 'USB unavailable. Check the cable and close Arduino Serial Monitor.'
    WAITING = 'Waiting for receiving-area firmware.'
    ONLINE = 'Receiving-area firmware connected.'


ZONE_MESSAGES = {f'ZONE {state.value}'.encode(): state for state in ZoneState}
DISTANCE_PREFIX = b'Distance: '
DISTANCE_VALUE = re.compile(rb'([0-9]{1,3})\.([0-9]) cm( \(out of range\))?')
DISTANCE_WAITING = 'Receiving sensor \N{MIDDLE DOT} Waiting for readings'
DISTANCE_WINDOW_SAMPLES = 12
DISTANCE_MIN_ECHOES = 6
DISTANCE_MIN_MISSES = 9
DISTANCE_ECHO_SPREAD_MM = 30
DISTANCE_DROP_MM = 35
DISTANCE_FRESH_SECONDS = 1.25
# A close echo may be a barrel already in the receiving area at startup.
DISTANCE_AUTO_REFERENCE_MIN_MM = 120
# The NodeMCU reports echoes below 20 mm as out of range.
DISTANCE_MANUAL_REFERENCE_MIN_MM = 20 + DISTANCE_DROP_MM


class DistanceChange:
    """Find a sustained change from the receiving area's background reflection."""

    def __init__(self):
        self.samples = deque(maxlen=DISTANCE_WINDOW_SAMPLES)
        self.reset_reference()

    def reset_reference(self, *, manual=False):
        self.has_reference = False
        self.reference_mm = None
        self.minimum_reference_mm = (
            DISTANCE_MANUAL_REFERENCE_MIN_MM if manual else DISTANCE_AUTO_REFERENCE_MIN_MM
        )
        self.reset_readings()

    def reset_readings(self):
        self.samples.clear()
        self.current_mm = None
        self.confirmed_at = None
        self.confirmed_zone = ZoneState.UNKNOWN

    def observe(self, sampled_at, millimeters, *, no_echo):
        self.samples.append((sampled_at, millimeters, no_echo))
        while sampled_at - self.samples[0][0] >= DISTANCE_FRESH_SECONDS:
            self.samples.popleft()

        echoes = sorted(value for _, value, _ in self.samples if value is not None)
        self.current_mm = None
        # Use the closest group of agreeing echoes. Stray readings cannot define a surface.
        for start in range(len(echoes) - DISTANCE_MIN_ECHOES + 1):
            stop = start + DISTANCE_MIN_ECHOES
            if echoes[stop - 1] - echoes[start] <= DISTANCE_ECHO_SPREAD_MM:
                self.current_mm = median(echoes[start:stop])
                break
        stable_mm = self.current_mm
        mostly_no_echo = sum(missed for _, _, missed in self.samples) >= DISTANCE_MIN_MISSES
        fresh = self.confirmed_at is not None and sampled_at - self.confirmed_at < DISTANCE_FRESH_SECONDS

        if not self.has_reference:
            if len(self.samples) < DISTANCE_WINDOW_SAMPLES:
                return ZoneState.UNKNOWN
            if stable_mm is None:
                if not mostly_no_echo:
                    return ZoneState.UNKNOWN
            elif stable_mm < self.minimum_reference_mm:
                return ZoneState.UNKNOWN
            self.reference_mm = stable_mm
            self.has_reference = True
            zone = ZoneState.CLEAR
        elif stable_mm is not None:
            if self.reference_mm is None or self.reference_mm - stable_mm >= DISTANCE_DROP_MM:
                zone = ZoneState.OCCUPIED
            else:
                zone = ZoneState.CLEAR
        elif mostly_no_echo and (self.confirmed_zone is not ZoneState.OCCUPIED or not fresh):
            zone = ZoneState.CLEAR
        else:
            return self.confirmed_zone if fresh else ZoneState.UNKNOWN

        self.confirmed_at = sampled_at
        self.confirmed_zone = zone
        return zone


class ReceivingBoard:
    """Own the NodeMCU port for both sensor reports and reward commands."""

    def __init__(self, port):
        self.port = port
        self.events = queue.SimpleQueue()
        self.done = threading.Event()
        self.reward_requested = threading.Event()
        self.calibration_requested = threading.Event()
        self.distance_change = DistanceChange()
        self.uses_distance = False
        self.state = None
        self.zone = ZoneState.UNKNOWN
        self.reward_deadline = None
        self.reward_started = False
        self.reward_opened = False
        self.thread = threading.Thread(target=self.run, name=f'NodeMCU {port}', daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.done.set()

    def request_reward(self):
        self.reward_requested.set()

    def request_calibration(self):
        self.calibration_requested.set()

    def report_board(self, state):
        if state is not self.state:
            self.state = state
            self.events.put(('board', state))

    def report_zone(self, zone):
        if zone is not self.zone:
            self.zone = zone
            self.events.put(('zone', zone))

    def finish_reward(self, state, message):
        self.reward_deadline = None
        self.reward_started = False
        self.reward_opened = False
        self.events.put(('reward', (state, message)))

    def report_unconfirmed_reward(self, *, heartbeat_current=False):
        state = RewardState.CHECK_BOX
        if self.reward_opened:
            message = 'NodeMCU sent the open position, but closure was not confirmed. Check the reward box.'
        elif self.reward_started:
            message = 'NodeMCU accepted the reward command, but opening was not confirmed. Check the reward box.'
        elif heartbeat_current:
            state = RewardState.RETRY
            message = 'No reward reply from NodeMCU. Check the box. If it did not move, select Retry reward.'
        else:
            message = 'NodeMCU did not acknowledge the reward command. Check the box and the USB connection.'
        self.finish_reward(state, message)

    def run(self):
        import serial

        last_error = None
        while not self.done.is_set():
            try:
                connection = serial.Serial(baudrate=115200, timeout=0.10, write_timeout=2, dsrdtr=False)
                connection.port = self.port
                connection.dtr = False
                connection.rts = False
                with connection as board:
                    board.reset_input_buffer()
                    self.report_board(BoardState.WAITING)
                    self.listen(board)
            except (OSError, ValueError) as error:
                detail = str(error)
                if detail != last_error or self.state is BoardState.ONLINE:
                    self.events.put(('log', f'NodeMCU on {self.port}: {detail}'))
                    last_error = detail
            self.report_board(BoardState.OFFLINE)
            self.report_zone(ZoneState.UNKNOWN)
            if self.reward_deadline is not None:
                self.report_unconfirmed_reward()
            elif self.reward_requested.is_set():
                self.reward_requested.clear()
                self.finish_reward(RewardState.RETRY, 'Reconnect the NodeMCU, then retry the reward.')
            self.done.wait(1)

    def listen(self, board):
        last_zone_at = None
        last_distance_at = None
        distance_change = self.distance_change
        distance_change.reset_readings()
        pending = b''
        discarding = False
        while not self.done.is_set():
            now = time.monotonic()
            if last_zone_at is not None and now - last_zone_at >= ZONE_STALE_SECONDS:
                last_zone_at = None
                last_distance_at = None
                distance_change.reset_readings()
                self.report_board(BoardState.WAITING)
                self.report_zone(ZoneState.UNKNOWN)
            if last_distance_at is not None and now - last_distance_at >= DISTANCE_FRESH_SECONDS:
                last_distance_at = None
                distance_change.reset_readings()
                self.events.put(('distance', 'Waiting for readings'))
                self.report_zone(ZoneState.UNKNOWN)
            if self.calibration_requested.is_set():
                self.calibration_requested.clear()
                distance_change.reset_reference(manual=True)
                self.report_zone(ZoneState.UNKNOWN)
            if self.reward_deadline is not None and now >= self.reward_deadline:
                self.report_unconfirmed_reward(heartbeat_current=last_zone_at is not None)
            if self.reward_requested.is_set():
                self.reward_requested.clear()
                if self.reward_deadline is None:
                    if last_zone_at is None:
                        self.finish_reward(RewardState.RETRY, 'Reconnect the NodeMCU, then retry the reward.')
                    else:
                        # A failed write can still deliver the command. Mark it attempted first.
                        self.reward_deadline = now + REWARD_ACK_SECONDS
                        # Invalidate any unfinished line before sending the command.
                        command = b'!\nREWARD\n'
                        if board.write(command) != len(command):
                            raise OSError('Incomplete reward command write.')
                        self.events.put(('log', f'Reward command written to {self.port}.'))

            chunk = board.read_until(b'\n', SERIAL_LINE_LIMIT)
            if not chunk:
                continue
            if chunk.endswith(b'\n'):
                line = pending + chunk
                if not discarding and len(line) <= SERIAL_LINE_LIMIT:
                    message = line.rstrip(b'\r\n')
                    zone = ZONE_MESSAGES.get(message)
                    if zone is not None:
                        last_zone_at = time.monotonic()
                        self.report_board(BoardState.ONLINE)
                        if not self.uses_distance:
                            self.report_zone(zone)
                    elif last_zone_at is not None and message.startswith(DISTANCE_PREFIX):
                        sampled_at = time.monotonic()
                        if self.read_distance(message[len(DISTANCE_PREFIX):], distance_change, sampled_at):
                            last_distance_at = sampled_at
                            self.uses_distance = True
                    elif self.reward_deadline is not None:
                        self.read_reward_receipt(message)
                pending = b''
                discarding = False
            elif not discarding:
                pending += chunk
                if len(pending) >= SERIAL_LINE_LIMIT:
                    discarding = True
                    pending = b''

    def read_distance(self, distance, change, sampled_at):
        no_echo = distance == b'no echo'
        if no_echo:
            millimeters, display = None, 'no echo'
        elif reading := DISTANCE_VALUE.fullmatch(distance):
            whole_cm, tenths_cm, warning = reading.groups()
            measured_mm = 10 * int(whole_cm) + int(tenths_cm)
            range_note = (warning or b'').decode('ascii')
            display = f'{measured_mm} mm{range_note}'
            millimeters = None if warning else measured_mm
        else:
            return False

        self.events.put(('distance', display))
        had_reference = change.has_reference
        zone = change.observe(sampled_at, millimeters, no_echo=no_echo)
        if change.has_reference:
            reference = 'no echo' if change.reference_mm is None else f'{change.reference_mm:g} mm'
            if not had_reference:
                self.events.put(('log', f'Receiving-area distance reference set to {reference}.'))
            elif zone is ZoneState.OCCUPIED and self.zone is not zone:
                self.events.put(('log', f'Receiving distance changed from {reference} to {change.current_mm:g} mm.'))
        self.report_zone(zone)
        return True

    def read_reward_receipt(self, message):
        if message == b'Reward started' and not self.reward_started:
            self.reward_started = True
            self.events.put(('log', 'NodeMCU accepted the reward command.'))
        elif message == b'Reward opened' and not self.reward_opened:
            self.reward_started = True
            self.reward_opened = True
            self.events.put(('log', 'NodeMCU sent the open position to the servo.'))
        elif message == b'Reward closed':
            if not self.reward_opened:
                self.finish_reward(
                    RewardState.CHECK_BOX,
                    'NodeMCU reported closing without an opening reply. Check the reward box.',
                )
                return
            self.events.put(('log', 'NodeMCU sent the closed position to the servo.'))
            self.finish_reward(RewardState.CONFIRMED, 'NodeMCU completed the reward cycle.')


def read_dashboard_settings(path):
    try:
        settings = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def reward_goal_value(value):
    if type(value) not in (int, str):
        return None
    try:
        goal = int(value)
    except ValueError:
        return None
    return goal if 1 <= goal <= MAX_REWARD_GOAL else None

class CameraPreview(ttk.Frame):
    SIZE = (320, 240)

    def __init__(self, parent):
        super().__init__(parent)
        self.status = tk.StringVar(value='')
        self.photo = None
        self.image_module = None
        self.newer_than = 0.0
        self.last_picture = 0.0
        header = ttk.Frame(self)
        header.pack(fill='x', pady=(0, 6))
        ttk.Label(header, text='AIM camera', font=('Segoe UI', 12, 'bold')).pack(side='left')
        self.live_label = ttk.Label(header, text='Live', foreground='#006b67')
        width, height = self.SIZE
        self.screen = tk.Canvas(self, width=width, height=height, bg='#142b37', highlightthickness=0)
        self.screen.pack()
        self.picture = self.screen.create_image(width // 2, height // 2)
        self.notice = self.screen.create_text(width // 2, height // 2, justify='center',
            width=width - 36, fill='#edf3f7', font=('Segoe UI', 11))

    def prepare(self):
        try:
            from PIL import Image, ImageTk
        except ImportError:
            self.show_notice('Camera preview needs Pillow in the project Python environment.')
            return False
        self.image_module, self.tk_image_module = Image, ImageTk
        return True

    def begin(self):
        self.newer_than = self.last_picture = time.monotonic()
        self.show_notice('Waiting for camera frames…')

    def show_notice(self, message):
        if self.status.get() == message:
            return
        self.status.set(message)
        self.screen.itemconfigure(self.picture, image='')
        self.photo = None
        self.screen.itemconfigure(self.notice, text=message)
        self.live_label.pack_forget()

    def render_jpeg(self, jpeg):
        image = self.image_module
        try:
            with image.open(io.BytesIO(jpeg), formats=['JPEG']) as frame:
                # Keep frame decoding small enough to leave Tk controls responsive.
                if frame.width * frame.height > 2_000_000:
                    return False
                frame.thumbnail(self.SIZE, image.Resampling.BILINEAR)
                self.photo = self.tk_image_module.PhotoImage(frame, master=self.screen)
        except (OSError, ValueError, image.DecompressionBombError, tk.TclError):
            return False
        self.screen.itemconfigure(self.picture, image=self.photo)
        if self.status.get() != 'Live':
            self.status.set('Live')
            self.screen.itemconfigure(self.notice, text='')
            self.live_label.pack(side='right')
        return True

    def receive(self, frames):
        sample = frames.read(self.newer_than)
        now = time.monotonic()
        if sample is not None:
            received_at, jpeg = sample
            self.newer_than = received_at
            if now - received_at < CAMERA_STALE_SECONDS and self.render_jpeg(jpeg):
                self.last_picture = received_at
        if now - self.last_picture >= CAMERA_STALE_SECONDS:
            self.show_notice('No recent frames. Check the AIM Wi-Fi connection.')



class ScoreCelebration(tk.Canvas):
    POINT_SECONDS = 1.25
    GOAL_SECONDS = 2.7
    HEIGHT = 218

    def __init__(self, parent):
        super().__init__(parent, width=640, height=self.HEIGHT, highlightthickness=0, takefocus=False)
        self.celebration = None
        self.timer = None
        self.reduced = False
        self.bind('<Configure>', self.draw)

    def set_reduced(self, reduced):
        self.reduced = reduced
        self.draw()

    def celebrate_point(self, points, target):
        self.clear_celebration()
        self.celebration = (time.monotonic(), points, target)
        self.place(relx=0.5, rely=0.5, y=76, anchor='n', relwidth=1.0, width=-48, height=self.HEIGHT)
        self.tk.call('raise', self._w)
        self.tick()

    def clear_celebration(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.celebration = None
        self.place_forget()
        self.delete('all')

    def destroy(self):
        self.clear_celebration()
        super().destroy()

    def tick(self):
        self.timer = None
        self.draw()
        if self.celebration is not None:
            self.timer = self.after(150 if self.reduced else 33, self.tick)

    def draw(self, event=None):
        if self.celebration is None:
            return
        started, points, target = self.celebration
        elapsed = time.monotonic() - started
        goal_phase = elapsed >= self.POINT_SECONDS
        if goal_phase and (points < target or elapsed >= self.POINT_SECONDS + self.GOAL_SECONDS):
            self.clear_celebration()
            return
        width = self.winfo_width()
        if width <= 1:
            width = self.winfo_reqwidth()
        self.delete('all')
        if goal_phase:
            self.draw_goal(width, elapsed - self.POINT_SECONDS)
        else:
            self.draw_point(width, elapsed)
        self.create_text(width / 2, self.HEIGHT - 34, text=f'{points} / {target} points',
                         fill='#e2f4fa', font=('Segoe UI', -23, 'bold'))

    def draw_point(self, width, elapsed):
        x = width / 2
        self.create_rectangle(0, 0, width, self.HEIGHT, fill='#074c76', outline='')
        self.create_rectangle(0, 0, width, 5, fill='#83d5f1', outline='')
        progress = 1.0 if self.reduced else min(elapsed / 0.52, 1.0)
        spread = 1 - (1 - progress) ** 3
        y = 86 + 9 * (1 - spread)
        radius_x, radius_y = 108 + 21 * spread, 47 + 13 * spread
        self.create_oval(x - radius_x - 8, y - radius_y - 7, x + radius_x + 8, y + radius_y + 7,
                         fill='#1a769f', outline='#71c6e4', width=2)
        self.create_oval(x - radius_x, y - radius_y, x + radius_x, y + radius_y,
                         fill='#09618f', outline='')
        if not self.reduced:
            for side in (-1, 1):
                outer_x = x + side * (min(width * 0.33, 235) + 16 * spread)
                for offset, color in ((-32, '#a8e5d9'), (0, '#8ee0ff'), (32, '#ffd486')):
                    self.create_line(outer_x - side * 24, y + offset * 0.65, outer_x, y + offset,
                                     width=6, fill=color, capstyle='round')
        self.create_text(x, y, text='+1', fill='#ffffff', font=('Segoe UI', -87, 'bold'))

    def draw_goal(self, width, elapsed):
        x = width / 2
        self.create_rectangle(0, 0, width, self.HEIGHT, fill='#005f55', outline='')
        self.create_rectangle(0, 0, width, 5, fill='#8ce0bc', outline='')
        if not self.reduced:
            colors = ('#83dfff', '#fed47e', '#adf1d2', '#dfc2ff',
                      '#ffa98e', '#abe6d6', '#95d8ff', '#ffca79')
            for side in (-1, 1):
                for index, color in enumerate(colors):
                    progress = (elapsed - index * 0.035) / (1.13 + index * 0.06)
                    if 0 <= progress < 1:
                        offset = width * (0.30 + 0.014 * index + 0.05 * progress)
                        particle_x = x + side * offset
                        rise = (125 + 28 * (index % 3)) * progress * (1 - progress)
                        particle_y = 62 + 21 * (index % 4) - rise + 31 * progress
                        tilt = 8 * math.sin(progress * math.tau + index)
                        self.create_line(particle_x - tilt, particle_y - 7,
                                         particle_x + tilt, particle_y + 7,
                                         width=6, fill=color, capstyle='round')
        self.create_oval(x - 35, 20, x + 35, 90, fill='#d5faee', outline='')
        self.create_line(x - 16, 55, x - 5, 66, x + 18, 43,
                         fill='#006b5e', width=7, capstyle='round', joinstyle='round')
        self.create_text(x, 128, text='Goal complete', fill='#ffffff',
                         font=('Segoe UI', -48, 'bold'))


class JourneyAnimation(tk.Canvas):
    """Show observed movement and sensor-confirmed deliveries."""

    def __init__(self, parent):
        super().__init__(parent, height=158, bg='#ffffff', highlightthickness=0)
        self.state = None
        self.outcome = None
        self.reduced = False
        self.bind('<Configure>', lambda event: self.draw())
        self.after(150, self.tick)

    def update_view(self, state, outcome):
        if (state, outcome) != (self.state, self.outcome):
            self.state, self.outcome = state, outcome
            self.draw()

    def set_reduced(self, reduced):
        self.reduced = reduced
        self.draw()

    def tick(self):
        if not self.reduced and self.state and (self.state.moving or self.state.turning):
            self.draw()
        self.after(150, self.tick)

    def draw(self):
        width = max(self.winfo_width(), 640)
        left, right = 80, width - 85
        self.delete('all')
        self.create_text(18, 18, anchor='w', text='AIM activity', fill='#163347', font=('Segoe UI', 13, 'bold'))
        self.create_text(width - 18, 18, anchor='e', text='Stage illustration', fill='#526779', font=('Segoe UI', 9))
        self.create_line(left, 108, right, 108, fill='#d7e5ec', width=12, capstyle='round')
        self.create_line(left, 108, right, 108, fill='#ffffff', width=2, dash=(8, 12))
        for x, title in ((left, 'START'), (right, 'RECEIVING AREA')):
            self.create_oval(x - 6, 102, x + 6, 114, fill='#567386', outline='')
            self.create_text(x, 139, text=title, fill='#526779', font=('Segoe UI', 10, 'bold'))
        if self.outcome is True:
            self.barrel(right, 77)
        if self.state and (self.state.moving or self.state.turning):
            phase = time.monotonic() if not self.reduced else 0
            self.draw_aim((left + right) / 2, 79, phase)
        elif self.outcome is None:
            self.draw_aim(left, 79, 0)

    def draw_aim(self, x, y, wheel_time):
        self.create_oval(x-45, y+24, x+46, y+34, fill='#dce6eb', outline='')
        # Black chassis, curved white shell and broad black screen/lid.
        self.create_polygon(x-38,y-30, x+35,y-31, x+40,y+19,
            x+24,y+27, x-30,y+27, x-40,y+17, fill='#24272c', outline='#13171c', smooth=True)
        self.create_polygon(x-38,y-27, x-18,y-32, x+32,y-30,
            x+35,y-1, x+23,y+5, x+13,y+2, x-5,y+3,
            x-24,y+15, x-28,y+26, x-38,y+21,
            fill='#f7f6f1', outline='#b9bfc2', width=1.5, smooth=True)
        self.create_oval(x-40,y-39, x+37,y-24, fill='#15191f', outline='#424950', width=2)
        self.create_arc(x-33,y-36,x+30,y-26,start=15,extent=150,
            style='arc',outline='#707b83',width=1)
        self.create_rectangle(x+32,y-22,x+39,y+12,fill='#15191f',outline='')
        self.create_oval(x+33,y-17,x+38,y-12,fill='#2f627a',outline='#8f9aa0')
        # The reference's grey V/X and blue E.
        self.create_text(x-17,y-10,text='V',fill='#62666b',font=('Segoe UI',12,'bold'))
        self.create_text(x-3,y-10,text='E',fill='#12528c',font=('Segoe UI',14,'bold'))
        self.create_text(x+11,y-10,text='X',fill='#62666b',font=('Segoe UI',12,'bold'))
        # Visible omniwheel: rotating rollers around a dark centre hub.
        cx, cy, radius = x-7, y+15, 20
        self.create_oval(cx-radius,cy-radius,cx+radius,cy+radius,fill='#15171a',outline='#06090c',width=2)
        angle = wheel_time * 3
        for i in range(8):
            a = angle + i*math.pi/4
            rx, ry = cx+16*math.cos(a), cy+16*math.sin(a)
            self.create_oval(rx-3,ry-3,rx+3,ry+3,fill='#42464a',outline='#080b0e')
        self.create_oval(cx-11,cy-11,cx+11,cy+11,fill='#2d3237',outline='#555c63')
        self.create_oval(cx-3,cy-3,cx+3,cy+3,fill='#090c10',outline='')

    def barrel(self, x, y):
        self.create_rectangle(x-10, y-12, x+10, y+10, fill='#0878bf', outline='#07568b', width=2)
        self.create_rectangle(x-10, y-2, x+10, y+2, fill='#ef8c31', outline='')
        self.create_oval(x-10, y-16, x+10, y-8, fill='#39a5e4', outline='#07568b')




class App:
    BG = '#eef3f7'
    INK = '#163347'

    def __init__(self, root, monitor=None):
        self.root = root
        self.settings_path = Path(__file__).resolve().with_name('dashboard_settings.json')
        settings = read_dashboard_settings(self.settings_path)
        saved_port = settings.get('reward_port', '')
        self.detected_ports = ()
        self.points = 0
        self.target = reward_goal_value(settings.get('reward_goal')) or DEFAULT_REWARD_GOAL
        self.board = None
        self.board_state = BoardState.OFFLINE
        self.zone = ZoneState.UNKNOWN
        self.last_valid_zone = ZoneState.UNKNOWN
        self.delivery_armed = False
        self.delivery_confirmation = DeliveryConfirmation()
        self.last_delivery_note = None
        self.outcome = None
        self.reward_state = RewardState.READY
        self.camera_active = False
        self.telemetry_sample = None
        self.last_motion = None
        self.last_delivery_phase = None
        self.monitor = monitor
        if self.monitor is None:
            from vex.settings import Settings

            try:
                host = Settings().host
            except (OSError, ValueError):
                host = '192.168.4.1'
            self.monitor = AIMMonitor(host)
            self.monitor.start()
        root.title(f'Smart Routine Assistant | {VERSION}')
        root.geometry('1060x920')
        root.minsize(760, 620)
        root.configure(bg=self.BG)
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background=self.BG)
        style.configure('TLabel', background=self.BG, foreground=self.INK, font=('Segoe UI', 11))
        style.configure('Title.TLabel', font=('Segoe UI', 25, 'bold'))
        style.configure('Stage.TLabel', font=('Segoe UI', 22, 'bold'), foreground='#006b67')
        style.configure('Mission.TLabel', font=('Segoe UI', 18, 'bold'))
        style.configure('Points.TLabel', font=('Segoe UI', 34, 'bold'))
        style.configure('TButton', font=('Segoe UI', 12, 'bold'), padding=(14, 10))
        style.configure('Start.TButton', background='#006b67', foreground='white')
        style.map('Start.TButton', background=[('disabled', '#dce4e9'), ('active', '#005652')],
            foreground=[('disabled', '#667985')])
        style.configure('TEntry', padding=6)
        style.configure('TCombobox', padding=6)
        style.configure('Horizontal.TProgressbar', background='#008c82', troughcolor='#d6e2e8')

        # Scrolling keeps enlarged instructions and controls accessible on laptops.
        viewport = ttk.Frame(root)
        viewport.pack(fill='both', expand=True)
        self.page = tk.Canvas(viewport, bg=self.BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(viewport, orient='vertical', command=self.page.yview)
        scrollbar.pack(side='right', fill='y')
        self.page.pack(side='left', fill='both', expand=True)
        self.page.configure(yscrollcommand=scrollbar.set)
        main = ttk.Frame(self.page, padding=24)
        window = self.page.create_window(0, 0, window=main, anchor='nw')
        main.bind('<Configure>', lambda e: self.page.configure(scrollregion=self.page.bbox('all')))
        self.page.bind('<Configure>', lambda e: self.page.itemconfigure(window, width=e.width))
        def wheel(event):
            if event.widget is not self.log_box:
                self.page.yview_scroll(-int(event.delta/120), 'units')
        root.bind('<MouseWheel>', wheel)
        root.bind('<Button-4>', lambda e: self.page.yview_scroll(-1, 'units'))
        root.bind('<Button-5>', lambda e: self.page.yview_scroll(1, 'units'))
        ttk.Label(main, text='Smart Routine Assistant', style='Title.TLabel').pack(anchor='w')
        self.mission_label = ttk.Label(main, text='Deliver the blue barrel to the marked receiving area.', style='Mission.TLabel', wraplength=960)
        self.mission_label.pack(anchor='w', pady=(3, 15))

        settings_row = ttk.Frame(main)
        settings_row.pack(fill='x')
        ttk.Label(settings_row, text='NodeMCU port').pack(side='left')
        self.port = tk.StringVar(value=saved_port.strip() if isinstance(saved_port, str) else '')
        self.port_box = ttk.Combobox(settings_row, textvariable=self.port, width=10)
        self.port_box.pack(side='left', padx=8)
        self.refresh_btn = ttk.Button(settings_row, text='Refresh ports', command=self.refresh_ports)
        self.refresh_btn.pack(side='left')
        ttk.Label(settings_row, text='Reward goal').pack(side='left', padx=(18, 7))
        self.goal = tk.StringVar(value=str(self.target))
        self.goal_box = ttk.Spinbox(settings_row, from_=1, to=MAX_REWARD_GOAL, textvariable=self.goal, width=5)
        self.goal_box.pack(side='left')
        self.save_settings_btn = ttk.Button(settings_row, text='Save settings', command=self.save_settings)
        self.save_settings_btn.pack(side='left', padx=(12, 0))
        settings_feedback = ttk.Frame(main)
        settings_feedback.pack(fill='x', pady=(5, 0))
        self.board_status = tk.StringVar()
        ttk.Label(settings_feedback, textvariable=self.board_status, wraplength=450).pack(side='left')
        self.settings_notice = tk.StringVar()
        ttk.Label(settings_feedback, textvariable=self.settings_notice, wraplength=200).pack(side='right')
        self.distance_status = tk.StringVar(value=DISTANCE_WAITING)
        ttk.Label(main, textvariable=self.distance_status, font=('Segoe UI', 12, 'bold')).pack(anchor='w', pady=(4, 0))

        self.connection = tk.StringVar(value='AIM Wi-Fi status unavailable')
        self.telemetry = tk.StringVar(value='')
        self.reward_status = tk.StringVar(value='The reward box opens when the goal is reached.')
        connection_row = ttk.Frame(main)
        connection_row.pack(fill='x', pady=(10, 18))
        ttk.Label(connection_row, textvariable=self.connection, wraplength=455).pack(side='left', fill='x')
        self.camera_requested = tk.BooleanVar(value=settings.get('show_camera') is True)
        self.camera_toggle = ttk.Checkbutton(connection_row, text='Show AIM camera',
            variable=self.camera_requested, command=self.toggle_camera)
        self.camera_toggle.pack(side='right')

        ttk.Label(main, textvariable=self.telemetry, wraplength=660).pack(anchor='w', pady=(0, 10))
        controls = ttk.Frame(main)
        controls.pack(fill='x', pady=(0, 14))
        self.reset_btn = ttk.Button(controls, text='New session', command=self.reset)
        self.reset_btn.pack(side='left')
        self.calibrate_btn = ttk.Button(controls, text='Calibrate empty area', command=self.calibrate_sensor)
        self.calibrate_btn.pack(side='left', padx=(10, 0))
        reward_row = ttk.Frame(main)
        reward_row.pack(fill='x', pady=(0, 14))
        self.reward_btn = ttk.Button(reward_row, text='Retry reward', style='Start.TButton', command=self.open_reward)
        ttk.Label(reward_row, textvariable=self.reward_status, wraplength=480).pack(side='left')

        work_area = ttk.Frame(main)
        work_area.pack(fill='x')
        work_area.columnconfigure(0, weight=1)
        task = ttk.Frame(work_area)
        task.grid(row=0, column=0, sticky='nsew')
        self.camera = CameraPreview(work_area)
        self.stage = tk.StringVar()
        self.instruction = tk.StringVar()
        stage_label = ttk.Label(task, textvariable=self.stage, style='Stage.TLabel', wraplength=350)
        stage_label.pack(fill='x')
        stage_label.bind('<Configure>', lambda event: stage_label.configure(wraplength=event.width))
        self.instruction_box = tk.Text(task, width=1, height=3, font=('Segoe UI', 22, 'bold'),
            bg=self.BG, fg=self.INK, relief='flat', borderwidth=0, highlightthickness=0,
            wrap='word', cursor='arrow', takefocus=False, padx=0, pady=0)
        self.instruction_box.pack(fill='x', pady=(8, 14))
        self.instruction_box.tag_configure('blue', foreground='#0865b2')
        self.instruction_box.tag_configure('orange', foreground='#a34c00')
        self.instruction.trace_add('write', self.render_instruction)
        self.instruction_box.bind('<Configure>', self.render_instruction)
        self.render_instruction()
        self.score = tk.StringVar()
        ttk.Label(task, textvariable=self.score, style='Points.TLabel').pack(anchor='w')
        self.progress = ttk.Progressbar(task, maximum=self.target, value=0)
        self.progress.pack(fill='x', pady=(8, 20))
        self.update_score()
        self.goal.trace_add('write', self.preview_reward_goal)

        self.animation = JourneyAnimation(main)
        self.animation.pack(fill='x', pady=(0, 12))
        self.celebration = ScoreCelebration(self.page)
        self.reduce_motion = tk.BooleanVar(value=settings.get('reduce_animation') is True)
        ttk.Checkbutton(main, text='Reduce animation', variable=self.reduce_motion,
            command=self.apply_motion_preference).pack(anchor='e', pady=(0, 8))
        self.apply_motion_preference()

        self.show_activity = tk.BooleanVar(value=False)
        activity_controls = ttk.Frame(main)
        activity_controls.pack(fill='x', pady=(14, 6))
        self.activity_toggle = ttk.Checkbutton(activity_controls, text='Show session activity',
            variable=self.show_activity, command=self.toggle_activity)
        self.activity_toggle.pack(side='left')
        self.save_log_btn = ttk.Button(activity_controls, text='Save session log', command=self.save_session_log)
        self.save_log_btn.pack(side='left', padx=8)
        self.open_log_folder_btn = ttk.Button(activity_controls, text='Open log folder', command=self.open_log_folder)
        self.open_log_folder_btn.pack(side='left')
        self.log_status = tk.StringVar()
        log_path_label = ttk.Label(main, textvariable=self.log_status, justify='left')
        log_path_label.pack(fill='x')
        log_path_label.bind('<Configure>', lambda event: log_path_label.configure(wraplength=event.width))
        self.log_box = tk.Text(main, height=6, font=('Segoe UI', 10), bg='white', fg=self.INK, relief='flat', padx=12, pady=8, state='disabled', wrap='word')
        self.safety_label = ttk.Label(main, text='To stop transport, use the AIM touchscreen or its own Stop control.', wraplength=820)
        self.safety_label.pack(anchor='w', pady=(8, 0))
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.port.trace_add('write', self.select_board)
        root.after(100, self.poll)
        self.refresh_ports()
        self.show_delivery_stage(None)
        self.update_controls()
        if self.camera_requested.get():
            self.toggle_camera()
        self.log(f'{VERSION} · Run {AIM_PROJECT} on AIM.')

    def render_instruction(self, *args):
        text = self.instruction.get()
        self.instruction_box.configure(state='normal')
        self.instruction_box.delete('1.0', 'end')
        self.instruction_box.insert('1.0', text)
        for match in re.finditer(r'\b(blue|orange)(?: barrel)?\b', text, re.IGNORECASE):
            self.instruction_box.tag_add(match.group(1).lower(),
                f'1.0+{match.start()}c', f'1.0+{match.end()}c')
        self.instruction_box.configure(state='disabled')
        self.root.after_idle(self.fit_instruction)

    def fit_instruction(self):
        if self.instruction_box.winfo_exists():
            lines = self.instruction_box.count('1.0', 'end-1c', 'displaylines')
            self.instruction_box.configure(height=max(2, (lines[0] if lines else 0) + 1))

    def toggle_camera(self):
        if self.camera_requested.get():
            self.camera.grid(row=0, column=1, sticky='ne', padx=(16, 0), pady=(0, 14))
            self.start_camera_preview()
        else:
            self.stop_camera_preview()
            self.camera.grid_remove()

    def start_camera_preview(self):
        if self.camera.prepare():
            self.camera.begin()
            self.monitor.set_camera(True)
            self.camera_active = True

    def stop_camera_preview(self):
        if self.camera_active:
            self.monitor.set_camera(False)
            self.camera_active = False
        self.camera.show_notice('')

    def toggle_activity(self):
        if self.show_activity.get():
            self.log_box.pack(fill='x', pady=(6, 8), before=self.safety_label)
        else:
            self.log_box.pack_forget()

    def log(self, text):
        self.log_box.configure(state='normal')
        self.log_box.insert('end', time.strftime('%H:%M:%S') + '  ' + text + '\n')
        self.log_box.see('end')
        self.log_box.configure(state='disabled')

    @property
    def session_log_folder(self):
        return Path(__file__).resolve().with_name('session_logs')

    def save_session_log(self):
        saved_at = datetime.now().astimezone()
        filename = f'INT4098_{saved_at:%Y-%m-%d_%H%M%S_%f}.txt'
        folder = self.session_log_folder
        destination = folder / filename
        contents = (
            f'INT4098 Smart Routine Assistant | {VERSION}\n'
            f'Saved: {saved_at.isoformat(timespec="seconds")}\n'
            f'AIM project: {AIM_PROJECT}\n'
            f'NodeMCU port: {self.port.get().strip() or "Unselected"}\n'
            f'Receiving area: {self.zone.value}\n'
            f'Confirmed points: {self.score.get()}\n'
            f'Reward: {self.reward_status.get()}\n'
            f'Monitor: {self.connection.get()}\n'
            f'Status: {self.stage.get()}\n\n'
            f'{self.log_box.get("1.0", "end-1c")}'
        )
        try:
            folder.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=folder) as staging:
                staged_log = Path(staging) / filename
                staged_log.write_text(contents, encoding='utf-8')
                staged_log.rename(destination)
        except OSError as error:
            self.log_status.set(f'Could not save: {error.strerror or error}')
            return
        self.log_status.set(f'Saved to {destination}')

    def open_log_folder(self):
        folder = self.session_log_folder
        if not folder.is_dir():
            self.log_status.set('Save a session log first.')
            return
        try:
            os.startfile(folder)
        except OSError as error:
            self.log_status.set(f'Could not open {folder}: {error.strerror or error}')

    def save_settings(self):
        goal = reward_goal_value(self.goal.get())
        if goal is None:
            self.settings_notice.set(f'Choose a goal from 1 to {MAX_REWARD_GOAL}.')
            return
        settings = {
            'reward_port': self.port.get().strip(),
            'reward_goal': goal,
            'show_camera': self.camera_requested.get(),
            'reduce_animation': self.reduce_motion.get(),
        }
        try:
            with TemporaryDirectory(dir=self.settings_path.parent) as staging:
                temporary = Path(staging) / self.settings_path.name
                temporary.write_text(json.dumps(settings, indent=2) + '\n', encoding='utf-8')
                temporary.replace(self.settings_path)
        except OSError as error:
            self.settings_notice.set('Could not save settings. See session activity.')
            self.log(f'Could not save settings: {error}')
            return
        self.settings_notice.set('Settings saved.')

    def preview_reward_goal(self, *args):
        goal = reward_goal_value(self.goal.get())
        if goal is not None and self.points == 0:
            self.target = goal
            self.update_score()

    def refresh_ports(self):
        from serial.tools import list_ports

        self.detected_ports = tuple(port.device for port in list_ports.comports())
        self.port_box['values'] = self.detected_ports
        if not self.port.get().strip() and len(self.detected_ports) == 1:
            self.port.set(self.detected_ports[0])
        self.select_board()

    def select_board(self, *args):
        port = self.port.get().strip()
        previous = self.board.port if self.board is not None else ''
        if port != previous:
            if self.board is not None:
                self.board.close()
            self.board_state = BoardState.WAITING if port else BoardState.OFFLINE
            self.reset_receiving_area()
            self.board = ReceivingBoard(port) if port else None
            if self.board is not None:
                self.board.start()
        self.update_board_status()

    def update_board_status(self):
        port = self.port.get().strip()
        if not port:
            message = 'Connect the NodeMCU by USB, then select its port.'
        elif port not in self.detected_ports and self.board_state is not BoardState.ONLINE:
            message = f'{port} not detected. Reconnect the board and refresh ports.'
        else:
            message = f'{port} · {self.board_state.value}'
        self.board_status.set(f'NodeMCU USB · {message}')

    def apply_motion_preference(self):
        reduced = self.reduce_motion.get()
        self.animation.set_reduced(reduced)
        self.celebration.set_reduced(reduced)

    def update_controls(self):
        self.goal_box.configure(state='disabled' if self.points else 'normal')
        waiting_for_reward = self.reward_state is RewardState.WAITING
        self.reset_btn.configure(state='disabled' if waiting_for_reward else 'normal')
        self.calibrate_btn.configure(state='normal' if self.can_calibrate_sensor else 'disabled')
        if self.reward_state is RewardState.RETRY:
            if not self.reward_btn.winfo_manager():
                self.reward_btn.pack(side='right')
            self.reward_btn.configure(state='normal' if self.board_state is BoardState.ONLINE else 'disabled')
        else:
            self.reward_btn.pack_forget()
        self.port_box.configure(state='disabled' if waiting_for_reward else 'readonly')
        self.refresh_btn.configure(state='disabled' if waiting_for_reward else 'normal')

    def update_score(self):
        self.score.set(f'{self.points} / {self.target} points')
        self.progress.configure(maximum=self.target, value=self.points)

    @property
    def pending_delivery(self):
        return self.delivery_armed and self.zone is ZoneState.OCCUPIED and self.points < self.target

    def reset_receiving_area(self):
        self.distance_status.set(DISTANCE_WAITING)
        self.last_valid_zone = ZoneState.UNKNOWN
        self.delivery_armed = False
        self.outcome = None
        self.delivery_confirmation.reset()
        self.last_delivery_note = None
        self.set_zone(ZoneState.UNKNOWN)

    @property
    def can_calibrate_sensor(self):
        return (self.board is not None and self.board.uses_distance is True
                and self.board_state is BoardState.ONLINE and self.reward_state is not RewardState.WAITING)

    def calibrate_sensor(self):
        if not self.can_calibrate_sensor:
            return
        self.reset_receiving_area()
        self.board.request_calibration()
        self.log('Calibrating the reference distance. Keep the receiving area empty and still.')

    def set_zone(self, zone):
        if zone is self.zone:
            return
        last_valid_zone = self.last_valid_zone
        if zone is not ZoneState.UNKNOWN:
            self.last_valid_zone = zone
        self.zone = zone
        self.last_delivery_note = None
        if zone is ZoneState.CLEAR:
            if not self.delivery_armed:
                self.delivery_confirmation.reset()
            elif last_valid_zone is ZoneState.OCCUPIED:
                self.delivery_confirmation.clear_placement()
            self.delivery_armed = True
            self.outcome = None
            self.log('Receiving area is clear.')
        elif zone is ZoneState.UNKNOWN and self.delivery_armed:
            self.log('Receiving area reading temporarily unavailable. Keeping the current delivery.')
        elif zone is ZoneState.UNKNOWN:
            self.log('Receiving area reading unavailable.')
        elif self.pending_delivery:
            self.log('Receiving area occupied. Checking for a completed delivery.')
        else:
            self.log('Receiving area occupied. Clear it before the next delivery.')

    def verify_delivery(self, vision_sample):
        if self.points == self.target or not self.delivery_armed:
            return
        if not self.delivery_confirmation.observe(vision_sample, self.pending_delivery):
            note = self.delivery_confirmation.wait_reason
            if self.pending_delivery and note != self.last_delivery_note:
                self.log(f'Delivery check · {note}')
                self.last_delivery_note = note
            return
        self.delivery_armed = False
        self.points += 1
        self.outcome = True
        self.goal.set(str(self.target))
        self.update_score()
        if self.delivery_confirmation.dropoff_retreat.confirmed:
            self.log('AIM reached Tag 0 and backed away after unloading.')
        self.log('Blue barrel released in the receiving area. One point earned.')
        goal_reached = self.points == self.target
        if goal_reached:
            self.open_reward()
        self.celebration.celebrate_point(self.points, self.target)

    def open_reward(self):
        if self.points != self.target or self.reward_state not in (RewardState.READY, RewardState.RETRY):
            return
        if self.board is None or (self.reward_state is RewardState.RETRY and self.board_state is not BoardState.ONLINE):
            return
        self.reward_state = RewardState.WAITING
        self.reward_status.set('Waiting for the reward box to open and close…')
        self.update_controls()
        self.board.request_reward()

    def reset(self):
        if self.reward_state is RewardState.WAITING:
            return
        if not messagebox.askyesno('New session', 'Reset the recorded points to zero?'):
            return
        if self.reward_state is RewardState.WAITING:
            return
        self.points = 0
        self.outcome = None
        self.delivery_armed = self.zone is ZoneState.CLEAR
        self.delivery_confirmation.reset()
        self.last_delivery_note = None
        self.reward_state = RewardState.READY
        self.update_score()
        self.celebration.clear_celebration()
        self.show_delivery_stage(self.fresh_aim_sample(DELIVERY_VISION_GAP_SECONDS))
        self.reward_status.set('The reward box opens when the goal is reached.')
        self.update_controls()
        self.log('New session. Points reset.')

    def fresh_aim_sample(self, max_age):
        if self.telemetry_sample is not None:
            received_at, _ = self.telemetry_sample
            if time.monotonic() - received_at < max_age:
                return self.telemetry_sample
        return None

    def show_delivery_stage(self, vision_sample):
        state = vision_sample[1] if vision_sample is not None else None
        if self.points == self.target:
            title = 'Reward goal reached'
            instruction = 'Remove the blue barrel and return AIM by hand before the next session.'
        elif state is not None and state.delivery_phase is AIMDeliveryPhase.STOPPED:
            title = 'AIM stopped'
            instruction = 'Check the message on AIM before retrying.'
        elif self.zone is ZoneState.UNKNOWN:
            title = 'Waiting for the receiving sensor'
            if self.delivery_armed:
                instruction = 'Delivery checking will resume when the sensor has a valid reading.'
            elif self.can_calibrate_sensor and not self.board.distance_change.has_reference:
                instruction = 'Clear the receiving area and keep it still while the reference is measured.'
            elif self.board_state is BoardState.ONLINE:
                instruction = 'Clear the receiving area and check the sensor alignment.'
            else:
                instruction = 'Connect the NodeMCU and check the USB status.'
        elif self.zone is ZoneState.OCCUPIED and not self.pending_delivery:
            title = 'Delivery scored' if self.outcome else 'Clear the receiving area'
            instruction = 'Remove the blue barrel and return AIM by hand for the next delivery.'
        elif state is None or state.blue_barrels is None:
            title = 'Waiting for AIM vision'
            instruction = 'Connect to AIM over Wi-Fi and run its project to verify the delivery.'
        elif self.pending_delivery:
            if state.delivery_phase is AIMDeliveryPhase.UNLOADING:
                title = 'Waiting for unloading'
            else:
                title = 'Receiving area occupied'
            instruction = self.delivery_confirmation.wait_reason
        elif state.turning or state.moving or state.program_active:
            title = 'AIM is turning' if state.turning else 'AIM is moving' if state.moving else 'AIM project is active'
            instruction = 'The point is counted after the delivery is verified.'
        else:
            title = 'Ready for delivery'
            instruction = f'Run {Path(AIM_PROJECT).stem} on AIM and follow its screen and voice prompts.'
        if title != self.stage.get():
            self.stage.set(title)
        if instruction != self.instruction.get():
            self.instruction.set(instruction)

    def update_telemetry(self):
        sample = self.monitor.status.read()
        if sample is not None:
            self.telemetry_sample = sample
        telemetry = self.fresh_aim_sample(TELEMETRY_STALE_SECONDS)
        state = telemetry[1] if telemetry is not None else None
        if state is None:
            connection = 'AIM Wi-Fi status unavailable'
            details = 'Run and check the project on the AIM touchscreen.'
            self.last_motion = None
        else:
            connection = 'AIM Wi-Fi monitor connected'
            if state.turning:
                motion = 'Turning'
            elif state.moving:
                motion = 'Moving'
            else:
                motion = 'Stationary'
            program = 'Program active' if state.program_active else 'No active program reported'
            details = f'{program} · {motion}'
            if state.battery is not None:
                details += f' · Battery {state.battery}%'
            if state.tags:
                details += ' · Tags in view ' + ', '.join(map(str, state.tags))
            if state.position is not None and (state.program_active or state.moving or state.turning):
                x, y = state.position
                details += f' · Estimated position X {x:.0f}, Y {y:.0f} mm'
            current_motion = (program, motion)
            if current_motion != self.last_motion:
                self.log(f'AIM monitor reports: {program} · {motion}')
                self.last_motion = current_motion
        if connection != self.connection.get():
            self.connection.set(connection)
            self.log(connection)
        if details != self.telemetry.get():
            self.telemetry.set(details)
        phase = state.delivery_phase if state is not None else None
        if phase is not self.last_delivery_phase:
            message = AIM_DELIVERY_MESSAGES.get(phase)
            if message:
                self.log(message)
            self.last_delivery_phase = phase
        vision_sample = self.fresh_aim_sample(DELIVERY_VISION_GAP_SECONDS)
        self.verify_delivery(vision_sample)
        self.show_delivery_stage(vision_sample)
        self.animation.update_view(state, self.outcome)

    def poll_board(self):
        if self.board is None:
            return
        try:
            while True:
                kind, value = self.board.events.get_nowait()
                if kind == 'log':
                    self.log(value)
                elif kind == 'board':
                    self.board_state = value
                    if value is not BoardState.ONLINE:
                        self.reset_receiving_area()
                    self.update_board_status()
                    self.log(f'NodeMCU on {self.board.port}: {value.value}')
                elif kind == 'zone':
                    self.set_zone(value)
                    if not self.board.uses_distance:
                        status = {
                            ZoneState.UNKNOWN: 'Waiting for a valid state',
                            ZoneState.CLEAR: 'Area clear',
                            ZoneState.OCCUPIED: 'Object detected',
                        }[value]
                        self.distance_status.set(f'Receiving sensor \N{MIDDLE DOT} {status}')
                elif kind == 'distance':
                    self.distance_status.set(f'Sensor distance \N{MIDDLE DOT} {value}')
                elif kind == 'reward':
                    self.reward_state, message = value
                    self.reward_status.set(message)
                    self.log(message)
        except queue.Empty:
            pass

    def poll(self):
        self.poll_board()
        self.update_telemetry()
        self.update_controls()
        if self.camera_active:
            self.camera.receive(self.monitor.frames)
        self.root.after(100, self.poll)

    def close(self):
        if self.board is not None:
            self.board.close()
        self.monitor.close()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()

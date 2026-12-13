#!python3.15
"""Ultra!Tetris — single-file 60 FPS Python 3.15 arcade Tetris with math OST & SFX.

Zero external image/audio files: all chiptune OST tracks and sound effects are
synthesized with `math` waveforms and played through `pygame.mixer` (falls back
silently if no audio device is present).
"""
from __future__ import annotations

import array
import math
import random
import sys
import time

try:
    import pygame
except ImportError:
    print("Ultra!Tetris requires pygame or pygame-ce (pip install pygame-ce).", file=sys.stderr)
    raise SystemExit(1)

FPS = 60
BOARD_W = 10
BOARD_H = 20
CELL = 24
WIN_W = 768
WIN_H = 576
SAMPLE_RATE = 44100
FILES = False

# NES-inspired 4-rotation tetromino definitions (I, O, T, S, Z, J, L)
PIECE_ORDER = ("T", "J", "Z", "O", "S", "L", "I")
PIECES: dict[str, list[list[tuple[int, int]]]] = {
    "T": [
        [(1, 0), (0, 1), (1, 1), (2, 1)],
        [(1, 0), (1, 1), (2, 1), (1, 2)],
        [(0, 1), (1, 1), (2, 1), (1, 2)],
        [(1, 0), (0, 1), (1, 1), (1, 2)],
    ],
    "J": [
        [(0, 0), (0, 1), (1, 1), (2, 1)],
        [(1, 0), (2, 0), (1, 1), (1, 2)],
        [(0, 1), (1, 1), (2, 1), (2, 2)],
        [(1, 0), (1, 1), (0, 2), (1, 2)],
    ],
    "Z": [
        [(0, 0), (1, 0), (1, 1), (2, 1)],
        [(2, 0), (1, 1), (2, 1), (1, 2)],
        [(0, 1), (1, 1), (1, 2), (2, 2)],
        [(1, 0), (0, 1), (1, 1), (0, 2)],
    ],
    "O": [
        [(1, 0), (2, 0), (1, 1), (2, 1)],
        [(1, 0), (2, 0), (1, 1), (2, 1)],
        [(1, 0), (2, 0), (1, 1), (2, 1)],
        [(1, 0), (2, 0), (1, 1), (2, 1)],
    ],
    "S": [
        [(1, 0), (2, 0), (0, 1), (1, 1)],
        [(1, 0), (1, 1), (2, 1), (2, 2)],
        [(1, 1), (2, 1), (0, 2), (1, 2)],
        [(0, 0), (0, 1), (1, 1), (1, 2)],
    ],
    "L": [
        [(2, 0), (0, 1), (1, 1), (2, 1)],
        [(1, 0), (1, 1), (1, 2), (2, 2)],
        [(0, 1), (1, 1), (2, 1), (0, 2)],
        [(0, 0), (1, 0), (1, 1), (1, 2)],
    ],
    "I": [
        [(0, 1), (1, 1), (2, 1), (3, 1)],
        [(2, 0), (2, 1), (2, 2), (2, 3)],
        [(0, 2), (1, 2), (2, 2), (3, 2)],
        [(1, 0), (1, 1), (1, 2), (1, 3)],
    ],
}

# Level-based gravity frames per row drop (NES-inspired curve)
GRAVITY_FRAMES = (
    48, 43, 38, 33, 28, 23, 18, 13, 8, 6,
    5, 5, 5, 4, 4, 4, 3, 3, 3, 2,
    2, 2, 2, 2, 2, 2, 2, 2, 2, 1,
)

PALETTE_SETS = (
    ((32, 148, 252), (80, 212, 252), (16, 72, 160)),
    ((56, 204, 88), (144, 244, 148), (20, 108, 40)),
    ((196, 72, 228), (242, 152, 252), (104, 24, 128)),
)


# =============================================================================
#  Procedural OST & SFX Synthesis (`math` waveforms -> stereo 16-bit PCM)
# =============================================================================

def _midi_to_hz(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _render_notes(notes: list[tuple[int, float, str, float]]) -> pygame.mixer.Sound | None:
    """Render `(midi_note, beats, wave_type, amp)` notes into a looping Sound."""
    if not pygame.mixer.get_init():
        return None
    beat_sec = 60.0 / 150.0  # brisk 150 BPM arcade tempo
    total_samples = max(1, int(sum(max(0.05, b) * beat_sec for _, b, _, _ in notes) * SAMPLE_RATE))
    buf = array.array("h", [0]) * (total_samples * 2)
    phase = 0.0
    cursor = 0.0
    for midi, beats, wave, amp in notes:
        dur = max(0.04, beats * beat_sec)
        n = int(dur * SAMPLE_RATE)
        end = min(total_samples, int(cursor * SAMPLE_RATE) + n)
        freq = _midi_to_hz(midi) if midi > 0 else 0.0
        step = freq / SAMPLE_RATE
        for idx in range(int(cursor * SAMPLE_RATE), end):
            local_t = (idx - int(cursor * SAMPLE_RATE)) / max(1, n)
            env = min(1.0, local_t * 24.0) * min(1.0, (1.0 - local_t) * 10.0)
            if freq <= 0.0:
                sample = 0.0
            elif wave == "square":
                s = math.sin(2.0 * math.pi * phase)
                sample = (1.0 if s >= 0.0 else -1.0) * 0.75 + 0.25 * math.sin(2.0 * math.pi * phase)
            elif wave == "triangle":
                # Smooth triangle via math.asin(math.sin(...))
                sample = (2.0 / math.pi) * math.asin(math.sin(2.0 * math.pi * phase))
            elif wave == "pulse":
                # 25% duty pulse synthesized with harmonic math
                sample = (1.0 if (phase % 1.0) < 0.25 else -1.0) * 0.8 + 0.2 * math.cos(2.0 * math.pi * phase)
            else:
                sample = math.sin(2.0 * math.pi * phase)
            val = int(max(-32767, min(32767, sample * amp * env * 22000)))
            buf[idx * 2] = max(-32767, min(32767, buf[idx * 2] + val))
            buf[idx * 2 + 1] = max(-32767, min(32767, buf[idx * 2 + 1] + val))
            phase = (phase + step) % 1.0
        cursor += dur
    return pygame.mixer.Sound(buffer=buf.tobytes())


def _render_sfx(kind: str) -> pygame.mixer.Sound | None:
    if not pygame.mixer.get_init():
        return None
    dur_map = {"move": 0.045, "rotate": 0.06, "lock": 0.08, "clear": 0.18, "tetris": 0.34, "level": 0.28, "gameover": 0.45}
    dur = dur_map.get(kind, 0.06)
    n = int(dur * SAMPLE_RATE)
    buf = array.array("h", [0]) * (n * 2)
    phase = 0.0
    for i in range(n):
        t = i / max(1, n)
        env = (1.0 - t) ** 1.4
        if kind == "move":
            f = 330.0 + 110.0 * t
            s = math.sin(2.0 * math.pi * phase)
        elif kind == "rotate":
            f = 440.0 + 280.0 * math.sin(math.pi * t)
            s = 1.0 if math.sin(2.0 * math.pi * phase) >= 0.0 else -1.0
        elif kind == "lock":
            f = 190.0 * (1.0 - 0.35 * t)
            s = (2.0 / math.pi) * math.asin(math.sin(2.0 * math.pi * phase))
        elif kind == "clear":
            f = 523.25 * (1.0 + 0.5 * t)
            s = math.sin(2.0 * math.pi * phase)
        elif kind == "tetris":
            f = 587.33 * (1.0 + 0.75 * math.sin(2.0 * math.pi * t))
            s = 1.0 if math.sin(2.0 * math.pi * phase) >= 0.0 else -1.0
        elif kind == "level":
            f = 440.0 * (2.0 ** (t * 0.5))
            s = (2.0 / math.pi) * math.asin(math.sin(2.0 * math.pi * phase))
        else:
            f = 320.0 * math.exp(-1.6 * t)
            s = (2.0 / math.pi) * math.asin(math.sin(2.0 * math.pi * phase))
        phase = (phase + f / SAMPLE_RATE) % 1.0
        v = int(max(-32767, min(32767, s * env * 18000)))
        buf[i * 2] = v
        buf[i * 2 + 1] = v
    return pygame.mixer.Sound(buffer=buf.tobytes())


def build_ost() -> dict[int, pygame.mixer.Sound | None]:
    """Build 3 original math-synthesized chiptune OST tracks (MUSIC-1/2/3)."""
    # Track 1: energetic minor-key arcade march inspired by classic Type-A tempo
    t1 = [
        (76, 1.0, "square", 0.55), (71, 0.5, "square", 0.50), (72, 0.5, "square", 0.50),
        (74, 1.0, "square", 0.55), (72, 0.5, "square", 0.50), (71, 0.5, "square", 0.50),
        (69, 1.0, "square", 0.55), (69, 0.5, "square", 0.50), (72, 0.5, "square", 0.50),
        (76, 1.0, "square", 0.55), (74, 0.5, "square", 0.50), (72, 0.5, "square", 0.50),
        (71, 1.5, "square", 0.55), (72, 0.5, "square", 0.50),
        (74, 1.0, "square", 0.55), (76, 1.0, "square", 0.55),
        (72, 1.0, "square", 0.55), (69, 1.0, "square", 0.55),
        (69, 1.0, "square", 0.55), (0, 1.0, "square", 0.0),
    ]
    # Track 2: upbeat pulse/triangle chiptune groove
    t2 = [
        (64, 0.5, "pulse", 0.55), (67, 0.5, "pulse", 0.55), (71, 0.5, "pulse", 0.55), (74, 0.5, "pulse", 0.55),
        (72, 1.0, "pulse", 0.55), (71, 0.5, "pulse", 0.50), (69, 0.5, "pulse", 0.50),
        (67, 0.5, "triangle", 0.65), (69, 0.5, "triangle", 0.65), (71, 0.5, "triangle", 0.65), (72, 0.5, "triangle", 0.65),
        (74, 1.0, "pulse", 0.55), (71, 1.0, "pulse", 0.55),
        (76, 1.0, "pulse", 0.55), (79, 0.5, "pulse", 0.55), (77, 0.5, "pulse", 0.55),
        (76, 1.5, "pulse", 0.55), (0, 0.5, "pulse", 0.0),
    ]
    # Track 3: brisk synth-arpeggio drive
    t3 = [
        (60, 0.5, "triangle", 0.65), (64, 0.5, "triangle", 0.65), (67, 0.5, "triangle", 0.65), (72, 0.5, "triangle", 0.65),
        (71, 0.5, "triangle", 0.65), (67, 0.5, "triangle", 0.65), (64, 0.5, "triangle", 0.65), (62, 0.5, "triangle", 0.65),
        (57, 0.5, "triangle", 0.65), (60, 0.5, "triangle", 0.65), (64, 0.5, "triangle", 0.65), (69, 0.5, "triangle", 0.65),
        (67, 0.5, "triangle", 0.65), (64, 0.5, "triangle", 0.65), (62, 0.5, "triangle", 0.65), (59, 0.5, "triangle", 0.65),
    ]
    return {1: _render_notes(t1), 2: _render_notes(t2), 3: _render_notes(t3)}


# =============================================================================
#  Game State & 60 FPS Loop
# =============================================================================

class UltraTetris:
    def __init__(self) -> None:
        pygame.init()
        try:
            pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=512)
        except pygame.error:
            pass
        self.screen = pygame.display.set_mode((WIN_W, WIN_H))
        pygame.display.set_caption("Ultra!Tetris — 60 FPS (Python 3.15)")
        self.clock = pygame.time.Clock()
        self.font_lg = pygame.font.SysFont("menlo", 28, bold=True) or pygame.font.Font(None, 36)
        self.font_md = pygame.font.SysFont("menlo", 18, bold=True) or pygame.font.Font(None, 24)
        self.font_sm = pygame.font.SysFont("menlo", 14) or pygame.font.Font(None, 18)

        self.ost = build_ost()
        self.sfx = {k: _render_sfx(k) for k in ("move", "rotate", "lock", "clear", "tetris", "level", "gameover")}
        self.music_channel = pygame.mixer.Channel(0) if pygame.mixer.get_init() else None

        # Menu selections
        self.scene = "menu"  # "menu" | "play" | "gameover" | "victory"
        self.game_type = "A-TYPE"  # "A-TYPE" or "B-TYPE"
        self.music_type = 1  # 1, 2, 3, or 0 (OFF)
        self.start_level = 0
        self.start_height = 0
        self.menu_row = 0  # 0: game_type, 1: music_type, 2: level, 3: height (B-Type)

        # Active board state
        self.board: list[list[int]] = []
        self.stats: dict[str, int] = {}
        self.cur_kind = "T"
        self.cur_rot = 0
        self.cur_x = 3
        self.cur_y = 0
        self.next_kind = "L"
        self.level = 0
        self.lines = 0
        self.lines_goal = 25
        self.score = 0
        self.top_score = 10000
        self.drop_counter = 0
        self.das_dir = 0
        self.das_timer = 0
        self.anim_t = 0.0
        self._apply_music()

    def _play_sfx(self, name: str) -> None:
        snd = self.sfx.get(name)
        if snd and self.music_type != 0:
            snd.play()

    def _apply_music(self) -> None:
        if self.music_channel is None:
            return
        self.music_channel.stop()
        if self.music_type in self.ost and self.ost[self.music_type] is not None:
            self.music_channel.play(self.ost[self.music_type], loops=-1)

    def _new_piece(self) -> None:
        self.cur_kind = self.next_kind
        self.next_kind = random.choice(PIECE_ORDER)
        self.cur_rot = 0
        self.cur_x = 3
        self.cur_y = 0
        self.drop_counter = 0
        self.stats[self.cur_kind] = self.stats.get(self.cur_kind, 0) + 1
        if not self._valid(self.cur_kind, self.cur_rot, self.cur_x, self.cur_y):
            self.scene = "gameover"
            self.top_score = max(self.top_score, self.score)
            self._play_sfx("gameover")

    def _start_game(self) -> None:
        self.board = [[0] * BOARD_W for _ in range(BOARD_H)]
        if self.game_type == "B-TYPE" and self.start_height > 0:
            junk_rows = min(12, self.start_height * 2)
            for r in range(BOARD_H - junk_rows, BOARD_H):
                hole = random.randrange(BOARD_W)
                for c in range(BOARD_W):
                    if c != hole and random.random() < 0.72:
                        self.board[r][c] = random.randint(1, 3)
        self.stats = {k: 0 for k in PIECE_ORDER}
        self.level = self.start_level
        self.lines = 0
        self.lines_goal = 25
        self.score = 0
        self.next_kind = random.choice(PIECE_ORDER)
        self._new_piece()
        self.scene = "play"
        self._apply_music()

    def _cells(self, kind: str, rot: int, px: int, py: int) -> list[tuple[int, int]]:
        return [(px + dx, py + dy) for dx, dy in PIECES[kind][rot % 4]]

    def _valid(self, kind: str, rot: int, px: int, py: int) -> bool:
        for x, y in self._cells(kind, rot, px, py):
            if x < 0 or x >= BOARD_W or y >= BOARD_H:
                return False
            if y >= 0 and self.board[y][x] != 0:
                return False
        return True

    def _try_move(self, dx: int, dy: int) -> bool:
        if self._valid(self.cur_kind, self.cur_rot, self.cur_x + dx, self.cur_y + dy):
            self.cur_x += dx
            self.cur_y += dy
            if dx != 0:
                self._play_sfx("move")
            return True
        return False

    def _try_rotate(self, delta: int = 1) -> None:
        nr = (self.cur_rot + delta) % 4
        for kick in (0, -1, 1, -2, 2):
            if self._valid(self.cur_kind, nr, self.cur_x + kick, self.cur_y):
                self.cur_rot = nr
                self.cur_x += kick
                self._play_sfx("rotate")
                return

    def _lock_piece(self) -> None:
        color_id = (self.level % 3) + 1
        for x, y in self._cells(self.cur_kind, self.cur_rot, self.cur_x, self.cur_y):
            if 0 <= y < BOARD_H and 0 <= x < BOARD_W:
                self.board[y][x] = color_id
        cleared = 0
        kept: list[list[int]] = []
        for row in self.board:
            if all(cell != 0 for cell in row):
                cleared += 1
            else:
                kept.append(row)
        while len(kept) < BOARD_H:
            kept.insert(0, [0] * BOARD_W)
        self.board = kept

        if cleared:
            line_pts = (0, 40, 100, 300, 1200)
            self.score = min(999999, self.score + line_pts[cleared] * (self.level + 1))
            self.top_score = max(self.top_score, self.score)
            if self.game_type == "A-TYPE":
                old_lines = self.lines
                self.lines += cleared
                new_lvl = max(self.start_level, self.lines // 10)
                if new_lvl > self.level:
                    self.level = new_lvl
                    self._play_sfx("level")
                elif cleared >= 4:
                    self._play_sfx("tetris")
                else:
                    self._play_sfx("clear")
                if old_lines < self.lines:
                    pass
            else:
                self.lines_goal = max(0, self.lines_goal - cleared)
                if cleared >= 4:
                    self._play_sfx("tetris")
                else:
                    self._play_sfx("clear")
                if self.lines_goal == 0:
                    self.score = min(999999, self.score + (self.level + 1) * 1000 + self.start_height * 500)
                    self.top_score = max(self.top_score, self.score)
                    self.scene = "victory"
                    self._play_sfx("level")
                    return
        else:
            self._play_sfx("lock")

        self._new_piece()

    def _step_play(self, keys: pygame.key.ScancodeWrapper) -> None:
        # Horizontal DAS / ARR
        move_dir = (-1 if keys[pygame.K_LEFT] or keys[pygame.K_a] else 0) + (
            1 if keys[pygame.K_RIGHT] or keys[pygame.K_d] else 0
        )
        if move_dir != self.das_dir:
            self.das_dir = move_dir
            self.das_timer = 0
            if move_dir != 0:
                self._try_move(move_dir, 0)
        elif move_dir != 0:
            self.das_timer += 1
            if self.das_timer >= 12 and (self.das_timer - 12) % 3 == 0:
                self._try_move(move_dir, 0)

        # Soft drop & gravity
        soft_drop = keys[pygame.K_DOWN] or keys[pygame.K_s]
        grav = GRAVITY_FRAMES[min(self.level, len(GRAVITY_FRAMES) - 1)]
        if soft_drop:
            grav = max(1, grav // 4)
        self.drop_counter += 1
        if self.drop_counter >= grav:
            self.drop_counter = 0
            if not self._try_move(0, 1):
                self._lock_piece()
            elif soft_drop:
                self.score = min(999999, self.score + 1)

    def _draw_block(self, x: int, y: int, pal_idx: int = 0) -> None:
        base, hi, lo = PALETTE_SETS[pal_idx % len(PALETTE_SETS)]
        rect = pygame.Rect(x, y, CELL, CELL)
        pygame.draw.rect(self.screen, base, rect)
        pygame.draw.line(self.screen, hi, (x, y), (x + CELL - 1, y), 2)
        pygame.draw.line(self.screen, hi, (x, y), (x, y + CELL - 1), 2)
        pygame.draw.line(self.screen, lo, (x + 1, y + CELL - 1), (x + CELL - 1, y + CELL - 1), 2)
        pygame.draw.line(self.screen, lo, (x + CELL - 1, y + 1), (x + CELL - 1, y + CELL - 1), 2)

    def _draw_menu(self) -> None:
        self.screen.fill((16, 18, 28))
        # Decorative math wave border strip
        for px in range(0, WIN_W, 8):
            wave_y = int(18 + 8 * math.sin(self.anim_t * 3.0 + px * 0.03))
            pygame.draw.rect(self.screen, (64, 160, 255), (px, wave_y, 6, 6))

        title = self.font_lg.render("ULTRA!TETRIS", True, (255, 224, 72))
        sub = self.font_sm.render("60 FPS • PYTHON 3.15 • MATH OST (NO FILES)", True, (140, 220, 255))
        self.screen.blit(title, (WIN_W // 2 - title.get_width() // 2, 46))
        self.screen.blit(sub, (WIN_W // 2 - sub.get_width() // 2, 84))

        music_label = f"MUSIC - {self.music_type}" if self.music_type else "OFF"
        rows = [
            ("GAME TYPE", self.game_type),
            ("MUSIC TYPE", music_label),
            ("START LEVEL", f"{self.start_level:02d}"),
            ("B-TYPE HEIGHT", f"{self.start_height}"),
        ]
        for idx, (label, val) in enumerate(rows):
            y = 148 + idx * 62
            selected = idx == self.menu_row
            box = pygame.Rect(150, y, WIN_W - 300, 46)
            pygame.draw.rect(self.screen, (38, 48, 76) if selected else (24, 28, 44), box, border_radius=4)
            pygame.draw.rect(self.screen, (255, 210, 64) if selected else (80, 92, 126), box, 2, border_radius=4)
            prefix = "▶ " if selected else "  "
            lbl = self.font_md.render(f"{prefix}{label}", True, (240, 244, 255))
            v_txt = self.font_md.render(f"< {val} >", True, (120, 255, 180) if selected else (180, 190, 215))
            self.screen.blit(lbl, (172, y + 12))
            self.screen.blit(v_txt, (WIN_W - 172 - v_txt.get_width(), y + 12))

        hint = self.font_sm.render("Up/Down: Select   Left/Right: Change   Enter/Space: Start   M: Cycle Music", True, (190, 200, 225))
        self.screen.blit(hint, (WIN_W // 2 - hint.get_width() // 2, WIN_H - 54))

    def _draw_play(self) -> None:
        self.screen.fill((14, 16, 24))
        board_x = (WIN_W - BOARD_W * CELL) // 2
        board_y = 48
        bw = BOARD_W * CELL
        bh = BOARD_H * CELL

        # Playfield backdrop & grid
        pygame.draw.rect(self.screen, (6, 8, 14), (board_x - 4, board_y - 4, bw + 8, bh + 8))
        pygame.draw.rect(self.screen, (140, 175, 220), (board_x - 4, board_y - 4, bw + 8, bh + 8), 3)
        for gx in range(1, BOARD_W):
            pygame.draw.line(self.screen, (22, 26, 38), (board_x + gx * CELL, board_y), (board_x + gx * CELL, board_y + bh))
        for gy in range(1, BOARD_H):
            pygame.draw.line(self.screen, (22, 26, 38), (board_x, board_y + gy * CELL), (board_x + bw, board_y + gy * CELL))

        # Placed blocks
        for r in range(BOARD_H):
            for c in range(BOARD_W):
                if self.board[r][c]:
                    self._draw_block(board_x + c * CELL, board_y + r * CELL, self.board[r][c] - 1)

        # Active piece
        pal_i = self.level % 3
        for x, y in self._cells(self.cur_kind, self.cur_rot, self.cur_x, self.cur_y):
            if y >= 0:
                self._draw_block(board_x + x * CELL, board_y + y * CELL, pal_i)

        # Left panel: piece statistics
        lx = 24
        pygame.draw.rect(self.screen, (24, 28, 42), (lx, board_y, 180, bh))
        pygame.draw.rect(self.screen, (95, 115, 155), (lx, board_y, 180, bh), 2)
        self.screen.blit(self.font_md.render("STATS", True, (255, 220, 90)), (lx + 14, board_y + 12))
        for idx, kind in enumerate(PIECE_ORDER):
            sy = board_y + 46 + idx * 54
            for dx, dy in PIECES[kind][0]:
                pygame.draw.rect(self.screen, PALETTE_SETS[pal_i][0], (lx + 16 + dx * 10, sy + dy * 10, 9, 9))
            cnt = self.font_md.render(f"{self.stats.get(kind, 0):03d}", True, (220, 235, 255))
            self.screen.blit(cnt, (lx + 78, sy + 4))

        # Right panel: score, level, lines, next piece
        rx = board_x + bw + 24
        rw = WIN_W - rx - 24
        pygame.draw.rect(self.screen, (24, 28, 42), (rx, board_y, rw, bh))
        pygame.draw.rect(self.screen, (95, 115, 155), (rx, board_y, rw, bh), 2)

        counter_label = "LINES" if self.game_type == "A-TYPE" else "REMAIN"
        counter_val = f"{self.lines:03d}" if self.game_type == "A-TYPE" else f"{self.lines_goal:03d}"
        info_lines = [
            (self.game_type, (255, 210, 75)),
            ("TOP", (150, 175, 210)),
            (f"{self.top_score:06d}", (255, 255, 255)),
            ("SCORE", (150, 175, 210)),
            (f"{self.score:06d}", (125, 255, 185)),
            ("LEVEL", (150, 175, 210)),
            (f"{self.level:02d}", (255, 220, 90)),
            (counter_label, (150, 175, 210)),
            (counter_val, (130, 215, 255)),
            ("NEXT", (150, 175, 210)),
        ]
        ty = board_y + 12
        for text, col in info_lines:
            surf = self.font_md.render(text, True, col)
            self.screen.blit(surf, (rx + 14, ty))
            ty += 28

        for dx, dy in PIECES[self.next_kind][0]:
            self._draw_block(rx + 26 + dx * CELL, ty + dy * CELL, pal_i)

        fps_lbl = self.font_sm.render(f"{self.clock.get_fps():.0f} FPS  |  Arrows/WASD: Move  Z/X/Up: Rot  M: Music  Esc: Menu", True, (165, 180, 210))
        self.screen.blit(fps_lbl, (24, WIN_H - 26))

    def _draw_end_overlay(self, title_str: str, accent: tuple[int, int, int]) -> None:
        self._draw_play()
        veil = pygame.Surface((WIN_W, WIN_H), pygame.SRCALPHA)
        veil.fill((8, 10, 18, 185))
        self.screen.blit(veil, (0, 0))
        t_surf = self.font_lg.render(title_str, True, accent)
        s_surf = self.font_md.render(f"FINAL SCORE: {self.score:06d}   LEVEL: {self.level:02d}", True, (255, 255, 255))
        r_surf = self.font_sm.render("Press Enter or Space for Menu  |  R to Quick Restart", True, (190, 210, 240))
        self.screen.blit(t_surf, (WIN_W // 2 - t_surf.get_width() // 2, WIN_H // 2 - 64))
        self.screen.blit(s_surf, (WIN_W // 2 - s_surf.get_width() // 2, WIN_H // 2 - 12))
        self.screen.blit(r_surf, (WIN_W // 2 - r_surf.get_width() // 2, WIN_H // 2 + 38))

    def run(self) -> None:
        while True:
            self.clock.tick(FPS)
            self.anim_t += 1.0 / FPS
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT:
                    pygame.quit()
                    return
                if ev.type == pygame.KEYDOWN:
                    if ev.key == pygame.K_m:
                        self.music_type = (self.music_type + 1) % 4
                        self._apply_music()
                    elif self.scene == "menu":
                        if ev.key in (pygame.K_UP, pygame.K_w):
                            self.menu_row = (self.menu_row - 1) % 4
                            self._play_sfx("move")
                        elif ev.key in (pygame.K_DOWN, pygame.K_s):
                            self.menu_row = (self.menu_row + 1) % 4
                            self._play_sfx("move")
                        elif ev.key in (pygame.K_LEFT, pygame.K_a, pygame.K_RIGHT, pygame.K_d):
                            delta = -1 if ev.key in (pygame.K_LEFT, pygame.K_a) else 1
                            if self.menu_row == 0:
                                self.game_type = "B-TYPE" if self.game_type == "A-TYPE" else "A-TYPE"
                            elif self.menu_row == 1:
                                self.music_type = (self.music_type + delta) % 4
                                self._apply_music()
                            elif self.menu_row == 2:
                                self.start_level = (self.start_level + delta) % 10
                            elif self.menu_row == 3:
                                self.start_height = (self.start_height + delta) % 6
                            self._play_sfx("rotate")
                        elif ev.key in (pygame.K_RETURN, pygame.K_SPACE):
                            self._play_sfx("level")
                            self._start_game()
                    elif self.scene == "play":
                        if ev.key == pygame.K_ESCAPE:
                            self.scene = "menu"
                        elif ev.key in (pygame.K_z, pygame.K_LCTRL):
                            self._try_rotate(-1)
                        elif ev.key in (pygame.K_x, pygame.K_UP, pygame.K_w):
                            self._try_rotate(1)
                    else:
                        if ev.key == pygame.K_r:
                            self._start_game()
                        elif ev.key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_ESCAPE):
                            self.scene = "menu"

            keys = pygame.key.get_pressed()
            if self.scene == "play":
                self._step_play(keys)
                self._draw_play()
            elif self.scene == "menu":
                self._draw_menu()
            elif self.scene == "victory":
                self._draw_end_overlay("CLEAR SUCCESS!", (110, 255, 165))
            else:
                self._draw_end_overlay("GAME OVER", (255, 95, 95))

            pygame.display.flip()


def main() -> int:
    if sys.version_info < (3, 14):
        print(f"Python 3.14+ recommended, got {sys.version}", file=sys.stderr)
    t0 = time.perf_counter()
    UltraTetris().run()
    _ = time.perf_counter() - t0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
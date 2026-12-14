# bpm_ui.py
from os import environ

environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import pygame
import time
import os

from mutagen.mp3 import MP3


def _format_duration(seconds):
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes:02d}:{secs:02d}"


def measure_bpm_ui(mp3_path):
    pygame.init()
    pygame.mixer.init()
    screen = pygame.display.set_mode((800, 400))
    pygame.display.set_caption("BPM Tapper")
    font = pygame.font.SysFont("arial", 24)
    bpm_font = pygame.font.SysFont("arial", 64, bold=True)
    small_font = pygame.font.SysFont("arial", 18)
    clock = pygame.time.Clock()

    try:
        audio = MP3(mp3_path)
        duration = audio.info.length
    except Exception:
        duration = 0

    taps = []
    bpm = 0
    playing = False
    paused = False

    btn_width = 100
    btn_height = 44
    btn_gap = 16
    total_btns_width = btn_width * 4 + btn_gap * 3
    btn_start_x = (800 - total_btns_width) // 2
    btn_y = 300
    btn_play = pygame.Rect(btn_start_x, btn_y, btn_width, btn_height)
    btn_pause = pygame.Rect(btn_start_x + (btn_width + btn_gap), btn_y, btn_width, btn_height)
    btn_stop = pygame.Rect(btn_start_x + (btn_width + btn_gap) * 2, btn_y, btn_width, btn_height)
    btn_next = pygame.Rect(btn_start_x + (btn_width + btn_gap) * 3, btn_y, btn_width, btn_height)

    def draw_button(rect, text, enabled=True, active=False):
        mouse = pygame.mouse.get_pos()
        if not enabled:
            color = (50, 50, 50)
        elif rect.collidepoint(mouse):
            color = (90, 150, 90) if active else (110, 110, 110)
        else:
            color = (70, 120, 70) if active else (70, 70, 70)
        pygame.draw.rect(screen, color, rect, border_radius=10)
        pygame.draw.rect(screen, (180, 180, 180), rect, 2, border_radius=10)
        label = font.render(text, True, (230, 230, 230) if enabled else (120, 120, 120))
        screen.blit(label, label.get_rect(center=rect.center))

    running = True
    while running:
        screen.fill((24, 24, 30))
        center_x = 800 // 2

        now_playing = font.render("Now Playing:", True, (200, 200, 210))
        screen.blit(now_playing, (40, 30))

        filename = font.render(os.path.basename(mp3_path).strip(), True, (230, 230, 230))
        screen.blit(filename, (60, 62))

        bpm_prefix = font.render("BPM:", True, (150, 150, 160))
        screen.blit(bpm_prefix, (center_x - bpm_prefix.get_width() // 2, 120))

        bpm_str = str(int(bpm)) if bpm else "--"
        bpm_label = bpm_font.render(bpm_str, True, (180, 230, 190))
        screen.blit(bpm_label, (center_x - bpm_label.get_width() // 2, 148))

        instructions = small_font.render("SPACE=Tap  |  ENTER=Save  |  ESC=Exit", True, (140, 140, 150))
        screen.blit(instructions, (center_x - instructions.get_width() // 2, 230))

        dur_label = small_font.render(f"Duration: {_format_duration(duration)}", True, (160, 160, 170))
        screen.blit(dur_label, (center_x - dur_label.get_width() // 2, 255))

        draw_button(btn_play, "Play", enabled=not playing)
        pause_text = "Resume" if paused else "Pause"
        draw_button(btn_pause, pause_text, enabled=playing)
        draw_button(btn_stop, "Stop")
        draw_button(btn_next, "Next")

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.mixer.music.stop()
                pygame.quit()
                return None, False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    now = time.time()
                    taps.append(now)
                    if len(taps) > 1:
                        intervals = [taps[i] - taps[i - 1] for i in range(1, len(taps))]
                        bpm = 60 / (sum(intervals) / len(intervals))
                elif event.key == pygame.K_RETURN and bpm:
                    pygame.mixer.music.stop()
                    pygame.mixer.quit()
                    pygame.quit()
                    return int(bpm), False
                elif event.key == pygame.K_ESCAPE:
                    pygame.mixer.music.stop()
                    pygame.mixer.quit()
                    pygame.quit()
                    return None, False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                if btn_play.collidepoint(event.pos) and not playing:
                    pygame.mixer.music.load(mp3_path)
                    pygame.mixer.music.play(start=15)
                    playing = True
                    paused = False
                elif btn_pause.collidepoint(event.pos) and playing:
                    if paused:
                        pygame.mixer.music.unpause()
                        paused = False
                    else:
                        pygame.mixer.music.pause()
                        paused = True
                        bpm = 0
                        taps = []
                elif btn_stop.collidepoint(event.pos):
                    pygame.mixer.music.stop()
                    playing = False
                    paused = False
                    bpm = 0
                    taps = []
                elif btn_next.collidepoint(event.pos):
                    pygame.mixer.music.stop()
                    return None, True

        pygame.display.flip()
        clock.tick(60)

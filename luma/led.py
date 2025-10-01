import serial
import time
import cv2
import mediapipe as mp
from gpiozero import PWMLED

# === Configurazione porta seriale ===
# Modifica '/dev/ttyACM0' se il tuo Arduino Ã¨ su un altro device
try:
    ser = serial.Serial('/dev/ttyACM0', 9600, timeout=1)
    time.sleep(2)  # breve pausa per lasciar inizializzare l'Arduino
except serial.SerialException as e:
    print(f"Errore nell'aprire la seriale: {e}")
    exit(1)

# === GPIO: LED PWM ===
led = PWMLED(17)

# === MediaPipe Hands setup ===
mp_hands = mp.solutions.hands
hands = mp_hands.Hands(
    max_num_hands=1,
    model_complexity=1,
    min_detection_confidence=0.7,
    min_tracking_confidence=0.7
)
mp_draw = mp.solutions.drawing_utils

# === Variabili di stato per gesture/LED ===
last_finger_count = None      # None = nessuna mano rilevata in precedenza
stable_since = None
last_action_time = 0
current_brightness = 0.0

# === Funzione di transizione morbida del LED ===
def smooth_set_brightness(target, duration=0.3, steps=10):
    global current_brightness
    delta = (target - current_brightness) / steps
    for _ in range(steps):
        current_brightness += delta
        led.value = max(0.0, min(1.0, current_brightness))
        time.sleep(duration / steps)
    current_brightness = target
    led.value = target

# === Inizializza la videocamera ===
cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

camera_attiva = False
print("Attendo dati da Arduino...")

try:
    while True:
        # 1) Leggi una riga dalla seriale (fino a timeout=1s)
        raw = ser.readline().decode(errors='ignore').strip()
        distanza_cm = None

        if raw.startswith("Distanza:"):
            # Mi aspetto stringhe "Distanza: XX.X cm"
            try:
                parts = raw.split()       # ["Distanza:", "23.7", "cm"]
                distanza_cm = float(parts[1])
            except (IndexError, ValueError):
                distanza_cm = None

        if distanza_cm is None:
            # nessun valore valido, riprovo
            continue

        print(f"[Seriale] Distanza misurata: {distanza_cm:.1f} cm")

        # 2) Se la distanza Ã¨ tra 10 e 200 cm, attivo la camera+gesture
        if 10.0 < distanza_cm < 200.0:
            if not camera_attiva:
                camera_attiva = True
                print("Distanza < 200 cm â†’ Attivo riconoscimento gesture + LED")

            # Leggo un frame
            ret, frame = cap.read()
            if not ret:
                continue

            frame = cv2.flip(frame, 1)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = hands.process(rgb)

            # 3) Determino se la mano Ã¨ presente
            hand_present = bool(results.multi_hand_landmarks)

            finger_count = 0
            if hand_present:
                # Qui rileviamo anche se Ã¨ mano sinistra o destra:
                handed_label = results.multi_handedness[0].classification[0].label  # â† aggiunto

                for hand_landmarks in results.multi_hand_landmarks:
                    mp_draw.draw_landmarks(frame, hand_landmarks, mp_hands.HAND_CONNECTIONS)

                    tips = [4, 8, 12, 16, 20]  # Pollice, indice, medio, anulare, mignolo
                    fingers = []

                    # Pollice: confronto asse X diverso per mano destra o sinistra
                    if handed_label == "Right":  # mano destra
                        if hand_landmarks.landmark[tips[0]].x < hand_landmarks.landmark[tips[0] - 1].x:
                            fingers.append(1)
                        else:
                            fingers.append(0)
                    else:  # mano sinistra
                        if hand_landmarks.landmark[tips[0]].x > hand_landmarks.landmark[tips[0] - 1].x:
                            fingers.append(1)
                        else:
                            fingers.append(0)

                    # Altre dita: confronto su Y con la PIP (identico per entrambe le mani)
                    for i in range(1, 5):
                        if hand_landmarks.landmark[tips[i]].y < hand_landmarks.landmark[tips[i] - 2].y:
                            fingers.append(1)
                        else:
                            fingers.append(0)

                    finger_count = sum(fingers)
            else:
                # Mano non presente: evito di forzare finger_count = 0
                finger_count = None

            # 4) Logica di stabilitÃ  + cooldown (solo se la mano Ã¨ presente)
            current_time = time.time()
            if hand_present:
                if last_finger_count is None or finger_count != last_finger_count:
                    stable_since = current_time
                    last_finger_count = finger_count
                else:
                    if stable_since and (current_time - stable_since >= 0.5) and (current_time - last_action_time >= 2.5):
                        last_action_time = current_time

                        if finger_count == 0:
                            print("Mano chiusa â†’ LED spento")
                            smooth_set_brightness(0.0)
                        elif finger_count == 5:
                            print("Mano aperta â†’ LED al massimo")
                            smooth_set_brightness(1.0)
                        else:
                            new_brightness = finger_count / 5.0
                            print(f"{finger_count} dita â†’ LuminositÃ  LED = {new_brightness:.1f}")
                            smooth_set_brightness(new_brightness)

                        stable_since = None

            # 5) Overlay su frame
            if hand_present:
                cv2.putText(frame, f"Dita: {finger_count}", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
            else:
                cv2.putText(frame, "Nessuna mano", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 0, 0), 2)

            cv2.rectangle(frame, (10, 50), (210, 80), (50, 50, 50), -1)
            filled = int(200 * current_brightness)
            cv2.rectangle(frame, (10, 50), (10 + filled, 80), (0, 255, 0), -1)
            cv2.putText(frame, f"{int(current_brightness * 100)}%",
                        (220, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

            cv2.imshow("Riconoscimento gesture con LED", frame)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

        else:
            # Distanza non nella soglia â†’ spengo camera/gesture (se erano attive)
            if camera_attiva:
                print("Distanza â‰¥ 200 cm (o â‰¤ 10 cm) â†’ Disattivo riconoscimento gesture + LED")
                camera_attiva = False
                cv2.destroyAllWindows()
            time.sleep(0.05)

except KeyboardInterrupt:
    print("\nInterrotto manualmente.")

finally:
    # Cleanup finale
    cap.release()
    cv2.destroyAllWindows()
    led.value = 0
    ser.close()
    print("Programma terminato. LED spento e seriale chiusa.")
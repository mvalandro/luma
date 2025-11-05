import serial
import time
import cv2
import mediapipe as mp
from gpiozero import PWMLED
import mariadb
from datetime import datetime

# === Configurazione porta seriale ===
try:
    ser = serial.Serial('/dev/ttyACM0', 9600, timeout=1)
    time.sleep(2)  # breve pausa per lasciar inizializzare l'Arduino
except serial.SerialException as e:
    print(f"Errore nell'aprire la seriale: {e}")
    exit(1)

# === Connessione al database MariaDB ===
try:
    db_conn = mariadb.connect(
        user="luma-remote",
        password="lumapi",
        host="localhost",
        port=3306,
        database="dbo_luma_main"
    )
    db_cursor = db_conn.cursor()
    print("Connessione a MariaDB riuscita.")
except mariadb.Error as e:
    print(f"Errore nella connessione a MariaDB: {e}")
    db_conn = None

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
last_finger_count = None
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

# === Funzione per salvare i dati nel database ===
def salva_brightness(brightness_value):
    if db_conn is None:
        print("Connessione DB non disponibile, salto il salvataggio.")
        return

    try:
        now = datetime.now()
        query = """
            INSERT INTO lumaBrightnessSaves (percentageBrightness, actionLocation, saveDate)
            VALUES (?, ?, ?)
        """
        db_cursor.execute(query, (int(brightness_value * 100), "Da codice python", now))
        db_conn.commit()
        print(f"Salvato nel DB: {int(brightness_value * 100)}% @ {now}")
    except mariadb.Error as e:
        print(f"Errore salvataggio su DB: {e}")

# === Inizializza la videocamera ===
cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

camera_attiva = False
print("Attendo dati da Arduino...")

try:
    while True:
        raw = ser.readline().decode(errors='ignore').strip()
        distanza_cm = None

        if raw.startswith("Distanza:"):
            try:
                parts = raw.split()
                distanza_cm = float(parts[1])
            except (IndexError, ValueError):
                distanza_cm = None

        if distanza_cm is None:
            continue

        print(f"[Seriale] Distanza misurata: {distanza_cm:.1f} cm")

        if 10.0 < distanza_cm < 200.0:
            if not camera_attiva:
                camera_attiva = True
                print("Distanza < 200 cm → Attivo riconoscimento gesture + LED")

            ret, frame = cap.read()
            if not ret:
                continue

            frame = cv2.flip(frame, 1)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = hands.process(rgb)

            hand_present = bool(results.multi_hand_landmarks)
            finger_count = 0

            if hand_present:
                handed_label = results.multi_handedness[0].classification[0].label

                for hand_landmarks in results.multi_hand_landmarks:
                    mp_draw.draw_landmarks(frame, hand_landmarks, mp_hands.HAND_CONNECTIONS)

                    tips = [4, 8, 12, 16, 20]
                    fingers = []

                    if handed_label == "Right":
                        if hand_landmarks.landmark[tips[0]].x < hand_landmarks.landmark[tips[0] - 1].x:
                            fingers.append(1)
                        else:
                            fingers.append(0)
                    else:
                        if hand_landmarks.landmark[tips[0]].x > hand_landmarks.landmark[tips[0] - 1].x:
                            fingers.append(1)
                        else:
                            fingers.append(0)

                    for i in range(1, 5):
                        if hand_landmarks.landmark[tips[i]].y < hand_landmarks.landmark[tips[i] - 2].y:
                            fingers.append(1)
                        else:
                            fingers.append(0)

                    finger_count = sum(fingers)
            else:
                finger_count = None

            current_time = time.time()
            if hand_present:
                if last_finger_count is None or finger_count != last_finger_count:
                    stable_since = current_time
                    last_finger_count = finger_count
                else:
                    if stable_since and (current_time - stable_since >= 0.5) and (current_time - last_action_time >= 2.5):
                        last_action_time = current_time

                        if finger_count == 0:
                            print("Mano chiusa → LED spento")
                            smooth_set_brightness(0.0)
                            salva_brightness(current_brightness)

                        elif finger_count == 5:
                            print("Mano aperta → LED al massimo")
                            smooth_set_brightness(1.0)
                            salva_brightness(current_brightness)

                        else:
                            new_brightness = finger_count / 5.0
                            print(f"{finger_count} dita → Luminosità LED = {new_brightness:.1f}")
                            smooth_set_brightness(new_brightness)
                            salva_brightness(current_brightness)

                        stable_since = None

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
            if camera_attiva:
                print("Distanza ≥ 200 cm (o ≤ 10 cm) → Disattivo riconoscimento gesture + LED")
                camera_attiva = False
                cv2.destroyAllWindows()
            time.sleep(0.05)

except KeyboardInterrupt:
    print("\nInterrotto manualmente.")

finally:
    cap.release()
    cv2.destroyAllWindows()
    led.value = 0
    ser.close()
    print("Programma terminato. LED spento e seriale chiusa.")
    if db_conn:
        db_conn.close()
        print("Connessione a MariaDB chiusa.")

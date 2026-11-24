import { useEffect, useState, type FormEvent } from "react";

import { api } from "./api";
import type { AuditEvent, Notification, Room } from "../shared/types";

export default function Admin() {
  const [rooms, setRooms] = useState<Room[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [roomId, setRoomId] = useState("R1");
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function load() {
    try {
      const [roomData, auditData, notificationData] = await Promise.all([
        api<Room[]>("/api/rooms"),
        api<AuditEvent[]>("/api/audit"),
        api<Notification[]>("/api/notifications")
      ]);
      setRooms(roomData);
      setAudit(auditData);
      setNotifications(notificationData);
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "管理数据加载失败");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage("");
    setError("");
    try {
      await api(`/api/rooms/${roomId}`, {
        method: "PATCH",
        body: JSON.stringify({ name: name.trim() })
      });
      setMessage("会议室已改名");
      setName("");
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "改名失败");
    }
  }

  return (
    <section className="panel admin-panel" data-testid="admin-panel">
      <div className="panel-heading">
        <h2>管理</h2>
        <button type="button" className="ghost" data-testid="refresh-admin" onClick={() => void load()}>
          刷新
        </button>
      </div>

      <form className="booking-form" data-testid="room-rename-form" onSubmit={rename}>
        <label>
          会议室
          <select
            data-testid="admin-room-select"
            value={roomId}
            onChange={(event) => setRoomId(event.target.value)}
          >
            {rooms.map((room) => (
              <option value={room.id} key={room.id}>
                {room.name} · {room.capacity} 人
              </option>
            ))}
          </select>
        </label>
        <label>
          新名称
          <input
            data-testid="room-name-input"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="例如：青竹 A"
          />
        </label>
        <button data-testid="save-room" type="submit">
          保存名称
        </button>
      </form>

      {message ? <p className="message success">{message}</p> : null}
      {error ? <p className="message error">{error}</p> : null}

      <div className="admin-grid">
        <div>
          <h3>审计记录</h3>
          <ul className="plain-list" data-testid="audit-list">
            {audit.map((event) => (
              <li key={event.id}>
                <strong>{event.action}</strong>
                <span>{event.actorId}</span>
                <small>{event.createdAt}</small>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>通知</h3>
          <ul className="plain-list" data-testid="notification-list">
            {notifications.map((item) => (
              <li key={item.id}>
                <strong>{item.event}</strong>
                <span>{item.status}</span>
                <small>{item.bookingId.slice(0, 8)}</small>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

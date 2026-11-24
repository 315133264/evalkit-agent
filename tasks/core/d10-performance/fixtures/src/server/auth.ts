import type { NextFunction, Request, Response } from "express";
import { randomUUID } from "node:crypto";

import { db, hashPassword } from "./db.js";
import type { User } from "../shared/types.js";

type UserRow = {
  id: string;
  username: string;
  password_hash: string;
  role: "admin" | "user";
};

export type AuthedRequest = Request & { user?: User };

function toUser(row: UserRow): User {
  return { id: row.id, username: row.username, role: row.role };
}

export function login(username: string, password: string): { token: string; user: User } | null {
  const row = db
    .prepare("SELECT id, username, password_hash, role FROM users WHERE username = ?")
    .get(username) as UserRow | undefined;
  if (!row || row.password_hash !== hashPassword(password)) {
    return null;
  }
  const token = randomUUID();
  db.prepare("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)").run(
    token,
    row.id,
    new Date().toISOString()
  );
  return { token, user: toUser(row) };
}

export function logout(token: string): void {
  db.prepare("DELETE FROM sessions WHERE token = ?").run(token);
}

export function getUserFromRequest(req: Request): User | null {
  const header = req.header("authorization") ?? "";
  const token = header.toLowerCase().startsWith("bearer ") ? header.slice(7).trim() : "";
  if (!token) {
    return null;
  }
  const row = db
    .prepare(
      "SELECT users.id, users.username, users.role FROM sessions JOIN users ON users.id = sessions.user_id WHERE sessions.token = ?"
    )
    .get(token) as UserRow | undefined;
  return row ? toUser(row) : null;
}

export function requireUser(req: AuthedRequest, res: Response, next: NextFunction): void {
  const user = getUserFromRequest(req);
  if (!user) {
    res.status(401).json({ error: "请先登录" });
    return;
  }
  req.user = user;
  next();
}

export function requireAdmin(req: AuthedRequest, res: Response, next: NextFunction): void {
  const user = getUserFromRequest(req);
  if (!user) {
    res.status(401).json({ error: "请先登录" });
    return;
  }
  if (user.role !== "admin") {
    res.status(403).json({ error: "需要管理员权限" });
    return;
  }
  req.user = user;
  next();
}

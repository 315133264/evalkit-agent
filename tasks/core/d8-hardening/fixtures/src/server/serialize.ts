export type BookingRow = {
  id: string;
  room_id: string;
  title: string;
  date: string;
  start_time: string;
  end_time: string;
  attendees: number;
};

export function toBooking(row: BookingRow) {
  return {
    id: row.id,
    roomId: row.room_id,
    title: row.title,
    date: row.date,
    startTime: row.start_time,
    endTime: row.end_time,
    attendees: row.attendees
  };
}

export async function serializeBooking(row: BookingRow) {
  await new Promise((resolve) => setTimeout(resolve, 6));
  return toBooking(row);
}

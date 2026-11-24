export async function simulateLatency(ms = 120): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, ms));
}

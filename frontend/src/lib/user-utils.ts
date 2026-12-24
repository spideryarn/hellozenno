/**
 * Utility functions for user-related operations and formatting
 */

/**
 * Formats a UUID to be shorter and more readable by taking just the first segment
 * Used for displaying user IDs in a consistent way across the application
 * 
 * @param id The UUID to format
 * @returns Formatted user ID (first segment of UUID)
 */
export function formatUserId(id: string | null | undefined): string {
  if (!id) return '';
  
  // If it looks like a UUID, format it to be shorter
  if (id.length > 8 && id.includes('-')) {
    // Return just the first part of the UUID
    return id.split('-')[0];
  }
  return id;
}

/**
 * Whether to offer deleting, renaming or moving something: only the person who added it, or an
 * admin, may. The server decides (see `may_change` in backend/utils/auth_utils.py), so this is
 * only for hiding buttons that wouldn't work.
 *
 * @param createdById Who added it, if that was recorded
 * @param viewer The page's `data`, which has these from the root layout
 */
export function canChange(
  createdById: string | null | undefined,
  viewer: { user?: { id: string } | null; is_admin?: boolean | null },
): boolean {
  if (!viewer.user) return false;
  return viewer.is_admin === true || createdById === viewer.user.id;
}

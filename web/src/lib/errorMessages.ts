import {
  ApiError,
  LookupStalledError,
  NetworkError,
  type ApiErrorCode,
} from "@/lib/api";

export interface FriendlyError {
  title: string;
  description: string;
}

/**
 * The API contract's stable error codes, each with a sensible message.
 * Branching happens on `code`, never on the server's `message`.
 */
const ERROR_MESSAGES: Record<ApiErrorCode, FriendlyError> = {
  invalid_riot_id: {
    title: "That Riot ID doesn't look right",
    description: "Enter it as gameName#tagLine, for example Faker#KR1.",
  },
  invalid_request: {
    title: "That request couldn't be processed",
    description: "Reload the page and try the lookup again.",
  },
  account_not_found: {
    title: "No Riot account matches that Riot ID",
    description:
      "Check the spelling of both the game name and the tag line, then try again.",
  },
  job_not_found: {
    title: "That lookup could not be found",
    description: "It may have expired. Start the lookup again.",
  },
  player_not_found: {
    title: "That lookup hasn't finished yet",
    description: "Your games were not ready to read. Try the lookup again.",
  },
  forbidden: {
    title: "Only the original browser can stop tracking",
    description: "Rank tracking can only be stopped from the browser that started it.",
  },
  riot_unavailable: {
    title: "Riot's servers are having trouble. Try again shortly",
    description:
      "Riot kept failing after several retries. Nothing is wrong with your Riot ID.",
  },
  internal_error: {
    title: "Something went wrong on our end",
    description: "Please try again in a moment.",
  },
};

export function describeError(error: unknown): FriendlyError {
  if (error instanceof NetworkError) {
    return {
      title: "Could not reach the Laning Lab service",
      description:
        "Check your connection and try again. If you set a custom API address, confirm it is running.",
    };
  }

  if (error instanceof LookupStalledError) {
    return {
      title: "This lookup is taking longer than expected",
      description:
        "Your games may still be loading. Try the lookup again in a few minutes.",
    };
  }

  if (error instanceof ApiError) {
    return (
      ERROR_MESSAGES[error.code] ?? {
        title: "Something went wrong",
        description: "Please try again in a moment.",
      }
    );
  }

  return {
    title: "Something went wrong",
    description: "Please try again in a moment.",
  };
}

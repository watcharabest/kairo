import type { AgentId } from "@/lib/types";

interface AgentEmblemProps {
  agentId: AgentId;
  className?: string;
}

export function AgentEmblem({
  agentId,
  className = "h-5 w-5",
}: AgentEmblemProps) {
  switch (agentId) {
    case "scout":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="8.5" strokeOpacity="0.45" />
          <circle cx="12" cy="12" r="4.5" strokeOpacity="0.8" />
          <path d="M12 3.5V6" />
          <path d="M12 18V20.5" />
          <path d="M3.5 12H6" />
          <path d="M18 12H20.5" />
          <path d="M12 12L17.5 6.5" />
          <circle cx="12" cy="12" r="1.2" fill="currentColor" stroke="none" />
        </svg>
      );
    case "gatekeeper":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <path d="M4.5 20V6.5L12 3.5L19.5 6.5V20" />
          <path d="M9 20V11H15V20" />
          <path d="M4.5 11H19.5" strokeOpacity="0.55" />
          <circle cx="12" cy="7.5" r="1" fill="currentColor" stroke="none" />
        </svg>
      );
    case "strategist":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <path d="M3.5 18.5H20.5" strokeOpacity="0.4" />
          <path d="M4 15.5L8.5 11L12.5 13.5L19.5 6.5" />
          <path d="M15.5 6.5H19.5V10.5" />
          <circle cx="8.5" cy="11" r="1.4" fill="currentColor" stroke="none" />
          <circle cx="12.5" cy="13.5" r="1.4" fill="currentColor" stroke="none" />
        </svg>
      );
    case "gap_sentinel":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <path d="M4 6.5H20" />
          <path d="M4 17.5H20" />
          <path d="M12 6.5V17.5" strokeDasharray="2 2.5" />
          <path d="M9.5 9.5L12 7L14.5 9.5" />
          <path d="M9.5 14.5L12 17L14.5 14.5" />
        </svg>
      );
    case "ml_oracle":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <circle cx="5.5" cy="7" r="1.8" />
          <circle cx="5.5" cy="17" r="1.8" />
          <circle cx="12" cy="12" r="2.2" />
          <circle cx="18.5" cy="7" r="1.8" />
          <circle cx="18.5" cy="17" r="1.8" />
          <path d="M7.1 8.1L10.2 10.6" />
          <path d="M7.1 15.9L10.2 13.4" />
          <path d="M13.8 10.6L16.9 8.1" />
          <path d="M13.8 13.4L16.9 15.9" />
        </svg>
      );
    case "catalyst":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <polygon points="12,3.5 19.5,12 12,20.5 4.5,12" strokeOpacity="0.65" />
          <polygon points="12,7.5 15.8,12 12,16.5 8.2,12" />
          <circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none" />
        </svg>
      );
    case "investment_committee":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <path d="M12 4v16" />
          <path d="M5 8h14" />
          <path d="M5 8l-2 5h4l-2-5z" />
          <path d="M19 8l-2 5h4l-2-5z" />
          <path d="M8 20h8" />
        </svg>
      );
    case "risk_coach":
      return (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={className}
          aria-hidden="true"
        >
          <path d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z" />
          <path d="M9 12l2 2 4-4" />
        </svg>
      );
  }
}

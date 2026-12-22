namespace RemoteDesk.Core;

/// <summary>Shared limits for one Host session.</summary>
public static class SessionLimits
{
    /// <summary>At most two Viewers may be connected to a Host at once.</summary>
    public const int MaxViewers = 2;

    /// <summary>At most one Viewer may control the Host at once.</summary>
    public const int MaxControllers = 1;
}

/// <summary>Result of asking a state machine to fire an event.</summary>
public enum TransitionResult
{
    /// <summary>The event was allowed and the state changed.</summary>
    Allowed,

    /// <summary>The event is not valid in the current state; the state did not change.</summary>
    Rejected,
}

/// <summary>
/// One rule shared by the Host and Viewer machines: a connection that is lost
/// (or an input that is not allowed) always ends control.
/// </summary>
public interface ISessionStateMachine<TState, TEvent>
    where TState : struct, Enum
    where TEvent : struct, Enum
{
    TState State { get; }

    TransitionResult Apply(TEvent @event);
}

/// <summary>Counts the Viewers connected to a Host and which of them (if any) controls it.</summary>
public sealed class ViewerRegistry
{
    private readonly List<string> _viewers = [];
    private string? _controller;

    public IReadOnlyList<string> Viewers => _viewers;

    public string? Controller => _controller;

    /// <summary>Adds a Viewer. Rejected when the Host already has <see cref="SessionLimits.MaxViewers"/>.</summary>
    public TransitionResult Connect(string viewerId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(viewerId);
        if (_viewers.Contains(viewerId) || _viewers.Count >= SessionLimits.MaxViewers)
        {
            return TransitionResult.Rejected;
        }

        _viewers.Add(viewerId);
        return TransitionResult.Allowed;
    }

    /// <summary>Removes a Viewer; if it was the controller, control ends too.</summary>
    public TransitionResult Disconnect(string viewerId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(viewerId);
        if (!_viewers.Remove(viewerId))
        {
            return TransitionResult.Rejected;
        }

        if (_controller == viewerId)
        {
            _controller = null;
        }

        return TransitionResult.Allowed;
    }

    /// <summary>Grants control to a connected Viewer. Rejected when another Viewer already controls.</summary>
    public TransitionResult GrantControl(string viewerId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(viewerId);
        if (!_viewers.Contains(viewerId) || _controller is not null)
        {
            return TransitionResult.Rejected;
        }

        _controller = viewerId;
        return TransitionResult.Allowed;
    }

    /// <summary>Ends control (a revoke, a release, or a lost connection).</summary>
    public TransitionResult EndControl()
    {
        if (_controller is null)
        {
            return TransitionResult.Rejected;
        }

        _controller = null;
        return TransitionResult.Allowed;
    }
}

using RemoteDesk.Core;

namespace RemoteDesk.Tests;

public class HostSessionTests
{
    private static HostSession Listening()
    {
        var host = new HostSession();
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Start));
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.ListenerReady));
        return host;
    }

    private static HostSession ActiveWith(string viewer)
    {
        var host = Listening();
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected(viewer));
        return host;
    }

    private static HostSession ActiveWithTwoViewersAndController()
    {
        var host = Listening();
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-1"));
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-2"));
        Assert.Equal(TransitionResult.Allowed, host.GrantControl("viewer-1"));
        return host;
    }

    [Fact]
    public void Starts_stopped()
    {
        Assert.Equal(HostState.Stopped, new HostSession().State);
    }

    [Theory]
    [InlineData(HostState.Stopped, HostEvent.Start, HostState.Starting)]
    [InlineData(HostState.Starting, HostEvent.ListenerReady, HostState.Listening)]
    [InlineData(HostState.Starting, HostEvent.StartFailed, HostState.Failed)]
    [InlineData(HostState.Listening, HostEvent.Stop, HostState.Stopping)]
    [InlineData(HostState.Listening, HostEvent.RuntimeFailed, HostState.Failed)]
    [InlineData(HostState.Active, HostEvent.Stop, HostState.Stopping)]
    [InlineData(HostState.Active, HostEvent.RuntimeFailed, HostState.Failed)]
    [InlineData(HostState.Active, HostEvent.ConnectionLost, HostState.Listening)]
    [InlineData(HostState.Stopping, HostEvent.ListenerStopped, HostState.Stopped)]
    [InlineData(HostState.Failed, HostEvent.Reset, HostState.Stopped)]
    public void Allowed_transitions(HostState from, HostEvent @event, HostState expected)
    {
        var host = Reach(from);

        Assert.Equal(TransitionResult.Allowed, host.Apply(@event));
        Assert.Equal(expected, host.State);
    }

    [Theory]
    [InlineData(HostState.Stopped, HostEvent.ListenerReady)]
    [InlineData(HostState.Stopped, HostEvent.Stop)]
    [InlineData(HostState.Stopped, HostEvent.Reset)]
    [InlineData(HostState.Starting, HostEvent.Stop)]
    [InlineData(HostState.Starting, HostEvent.ConnectionLost)]
    [InlineData(HostState.Listening, HostEvent.ListenerReady)]
    [InlineData(HostState.Listening, HostEvent.Start)]
    [InlineData(HostState.Listening, HostEvent.ConnectionLost)]
    [InlineData(HostState.Listening, HostEvent.Reset)]
    [InlineData(HostState.Active, HostEvent.Start)]
    [InlineData(HostState.Active, HostEvent.ListenerReady)]
    [InlineData(HostState.Active, HostEvent.Reset)]
    [InlineData(HostState.Stopping, HostEvent.Stop)]
    [InlineData(HostState.Stopping, HostEvent.ConnectionLost)]
    [InlineData(HostState.Failed, HostEvent.Start)]
    [InlineData(HostState.Failed, HostEvent.Stop)]
    public void Invalid_transitions_are_rejected_and_do_not_change_state(HostState from, HostEvent @event)
    {
        var host = Reach(from);

        Assert.Equal(TransitionResult.Rejected, host.Apply(@event));
        Assert.Equal(from, host.State);
    }

    [Fact]
    public void At_most_two_viewers_can_connect()
    {
        var host = Listening();

        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-1"));
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-2"));
        Assert.Equal(TransitionResult.Rejected, host.ViewerConnected("viewer-3"));
        Assert.Equal(2, host.Viewers.Count);
        Assert.Equal(HostState.Active, host.State);
        Assert.DoesNotContain("viewer-3", host.Viewers);
    }

    [Fact]
    public void A_viewer_cannot_connect_twice_or_while_not_listening()
    {
        var host = ActiveWith("viewer-1");

        Assert.Equal(TransitionResult.Rejected, host.ViewerConnected("viewer-1"));
        Assert.Equal(TransitionResult.Rejected, host.ViewerDisconnected("nobody"));
        Assert.Equal(HostState.Active, host.State);

        var stopped = new HostSession();
        Assert.Equal(TransitionResult.Rejected, stopped.ViewerConnected("viewer-1"));
    }

    [Fact]
    public void At_most_one_controller_and_only_a_connected_viewer()
    {
        var host = Listening();
        Assert.Equal(TransitionResult.Rejected, host.GrantControl("viewer-1"));

        host.ViewerConnected("viewer-1");
        host.ViewerConnected("viewer-2");

        Assert.Equal(TransitionResult.Rejected, host.GrantControl("viewer-3"));
        Assert.Equal(TransitionResult.Allowed, host.GrantControl("viewer-1"));
        Assert.Equal(TransitionResult.Rejected, host.GrantControl("viewer-2"));
        Assert.Equal("viewer-1", host.Controller);
    }

    [Fact]
    public void Losing_the_connection_always_ends_control_and_drops_viewers()
    {
        var host = ActiveWith("viewer-1");
        host.GrantControl("viewer-1");

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.ConnectionLost));
        Assert.Equal(HostState.Listening, host.State);
        Assert.Null(host.Controller);
        Assert.Empty(host.Viewers);
    }

    [Fact]
    public void Viewers_leaving_returns_to_listening_and_clears_a_controller()
    {
        var host = Listening();
        host.ViewerConnected("viewer-1");
        host.ViewerConnected("viewer-2");
        host.GrantControl("viewer-1");

        Assert.Equal(TransitionResult.Allowed, host.ViewerDisconnected("viewer-1"));
        Assert.Null(host.Controller);
        Assert.Equal(HostState.Active, host.State);

        Assert.Equal(TransitionResult.Allowed, host.ViewerDisconnected("viewer-2"));
        Assert.Equal(HostState.Listening, host.State);
        Assert.Empty(host.Viewers);
    }

    [Fact]
    public void Stop_and_revoke_end_control()
    {
        var host = ActiveWith("viewer-1");
        host.GrantControl("viewer-1");
        Assert.Equal(TransitionResult.Allowed, host.RevokeControl());
        Assert.Null(host.Controller);
        Assert.Equal(TransitionResult.Rejected, host.RevokeControl());

        host.GrantControl("viewer-1");
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Stop));
        Assert.Null(host.Controller);
        Assert.Equal(HostState.Stopping, host.State);
    }

    [Fact]
    public void A_runtime_failure_ends_control()
    {
        var host = ActiveWith("viewer-1");
        host.GrantControl("viewer-1");

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.RuntimeFailed));
        Assert.Null(host.Controller);
        Assert.Equal(HostState.Failed, host.State);
    }

    [Fact]
    public void Only_the_controller_can_release_control()
    {
        var host = Listening();
        host.ViewerConnected("viewer-1");
        host.ViewerConnected("viewer-2");
        host.GrantControl("viewer-1");

        Assert.Equal(TransitionResult.Rejected, host.ReleaseControl("viewer-2"));
        Assert.Equal("viewer-1", host.Controller);
        Assert.Equal(TransitionResult.Allowed, host.ReleaseControl("viewer-1"));
        Assert.Null(host.Controller);
        Assert.Equal(TransitionResult.Rejected, host.ReleaseControl("viewer-1"));
    }

    [Fact]
    public void Stop_and_restart_accepts_a_new_viewer()
    {
        var host = ActiveWithTwoViewersAndController();

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Stop));
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.ListenerStopped));
        Assert.Empty(host.Viewers);
        Assert.Null(host.Controller);

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Start));
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.ListenerReady));
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-3"));
        Assert.Equal(["viewer-3"], host.Viewers);
        Assert.Equal(HostState.Active, host.State);
    }

    [Fact]
    public void Runtime_failure_and_reset_accepts_a_new_viewer()
    {
        var host = ActiveWithTwoViewersAndController();

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.RuntimeFailed));
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Reset));
        Assert.Empty(host.Viewers);
        Assert.Null(host.Controller);

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.Start));
        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.ListenerReady));
        Assert.Equal(TransitionResult.Allowed, host.ViewerConnected("viewer-3"));
        Assert.Equal(["viewer-3"], host.Viewers);
        Assert.Equal(HostState.Active, host.State);
    }

    [Fact]
    public void All_viewers_left_clears_viewers_and_controller()
    {
        var host = ActiveWithTwoViewersAndController();

        Assert.Equal(TransitionResult.Allowed, host.Apply(HostEvent.AllViewersLeft));
        Assert.Equal(HostState.Listening, host.State);
        Assert.Empty(host.Viewers);
        Assert.Null(host.Controller);
    }

    public static TheoryData<HostEvent> HostEvents()
    {
        var events = new TheoryData<HostEvent>();
        foreach (var @event in Enum.GetValues<HostEvent>())
        {
            events.Add(@event);
        }

        return events;
    }

    [Theory]
    [MemberData(nameof(HostEvents))]
    public void Leaving_Active_clears_viewers_and_controller(HostEvent @event)
    {
        var host = ActiveWithTwoViewersAndController();

        host.Apply(@event);

        if (host.State != HostState.Active)
        {
            Assert.Empty(host.Viewers);
            Assert.Null(host.Controller);
        }
    }

    private static HostSession Reach(HostState state)
    {
        var host = new HostSession();
        switch (state)
        {
            case HostState.Stopped:
                return host;
            case HostState.Starting:
                host.Apply(HostEvent.Start);
                return host;
            case HostState.Listening:
                host.Apply(HostEvent.Start);
                host.Apply(HostEvent.ListenerReady);
                return host;
            case HostState.Active:
                host.Apply(HostEvent.Start);
                host.Apply(HostEvent.ListenerReady);
                host.ViewerConnected("viewer-1");
                return host;
            case HostState.Stopping:
                host.Apply(HostEvent.Start);
                host.Apply(HostEvent.ListenerReady);
                host.Apply(HostEvent.Stop);
                return host;
            case HostState.Failed:
                host.Apply(HostEvent.Start);
                host.Apply(HostEvent.StartFailed);
                return host;
            default:
                throw new ArgumentOutOfRangeException(nameof(state));
        }
    }
}

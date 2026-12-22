using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using RemoteDesk.Core;

namespace RemoteDesk.App.ViewModels;

/// <summary>Shell view model: holds the three screens and the navigation between them.</summary>
public partial class MainViewModel : ViewModelBase
{
    public MainViewModel()
    {
        Home = new HomeViewModel(this);
        Share = new ShareViewModel();
        Connect = new ConnectViewModel();
        Current = Home;
    }

    public HomeViewModel Home { get; }

    public ShareViewModel Share { get; }

    public ConnectViewModel Connect { get; }

    [ObservableProperty]
    public partial ViewModelBase Current { get; set; }

    [RelayCommand]
    private void ShowHome() => Current = Home;

    [RelayCommand]
    private void ShowShare() => Current = Share;

    [RelayCommand]
    private void ShowConnect() => Current = Connect;
}

/// <summary>Start screen: explains the two roles and opens Share or Connect.</summary>
public partial class HomeViewModel(MainViewModel shell) : ViewModelBase
{
    public string Title => "RemoteDesk";

    public string Summary =>
        "Share this computer's screen with a Viewer you approve, or connect to a Host. " +
        "Networking is not built yet; this screen is the app shell only.";

    [RelayCommand]
    private void ShareThisComputer() => shell.Current = shell.Share;

    [RelayCommand]
    private void ConnectToHost() => shell.Current = shell.Connect;

    [RelayCommand]
    private void Back() => shell.Current = shell.Home;
}

/// <summary>Share (Host) screen. Nothing can start yet, so the action is disabled.</summary>
public partial class ShareViewModel : ViewModelBase
{
    public string Title => "Share this computer";

    public HostState State => HostState.Stopped;

    public string StateText => State.ToString();

    public string LimitText =>
        $"At most {SessionLimits.MaxViewers} Viewers and {SessionLimits.MaxControllers} controller.";

    public string ActionLabel => "Not available yet";

    public bool CanStart => false;
}

/// <summary>Connect (Viewer) screen. Nothing can connect yet, so the action is disabled.</summary>
public partial class ConnectViewModel : ViewModelBase
{
    public string Title => "Connect to a Host";

    public ViewerState State => ViewerState.Disconnected;

    public string StateText => State.ToString();

    public string ActionLabel => "Not available yet";

    public bool CanConnect => false;
}

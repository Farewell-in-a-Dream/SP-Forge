// Run after the regular host and save/load checks in an independent world.
// The temporary carrier uses the same skeleton, never a production mesh edit.
{
    SP_REQUIRE(!Config.Followers.IsEmpty() && !Config.Post.IsEmpty(),"follower test has a native route");
    auto* Native=LoadClass<UAnimInstance>(nullptr,*(Config.Post+TEXT(".")+FPackageName::GetShortName(Config.Post)+TEXT("_C")));
    SP_REQUIRE(Native && Native!=Host,"official body post-process stand-in");
    Mesh->SetPostProcessAnimBlueprint(Native);
    Target->RegisterComponent();
    Target->SetLastRenderTime(W->GetTimeSeconds());
    auto Pump=[&](int Frames){
        for(int I=0;I<Frames;++I){
            ++GFrameCounter;
            Target->SetLastRenderTime(W->GetTimeSeconds());
            W->GetTimerManager().Tick(1.f/60.f);
            FlushAsyncLoading();
            W->GetLatentActionManager().BeginFrame();
            W->GetLatentActionManager().ProcessLatentActions(nullptr,1.f/60.f);
        }
    };
    SP_REQUIRE(Target->GetPostProcessInstance() && Target->GetPostProcessInstance()->GetClass()==Native,
               "body is running the original graph");
    int32 Number=0;
    for(const FString& Package:Config.Followers){
        auto* Entry=Cast<UAnimBlueprintGeneratedClass>(LoadClass<UAnimInstance>(nullptr,*(Package+TEXT(".ABP_SPFollowEntry_C"))));
        SP_REQUIRE(Entry && Entry->GetTargetSkeleton()==Mesh->GetSkeleton() &&
                   Entry->IsFunctionImplementedInScript(TEXT("BlueprintBeginPlay")) &&
                   Entry->IsFunctionImplementedInScript(TEXT("BlueprintInitializeAnimation")),
                   "accessory graph loads with both lifecycle events");
        const auto* ViewField=FindFProperty<FObjectPropertyBase>(Entry,TEXT("SPView"));
        const auto* BodyField=FindFProperty<FObjectPropertyBase>(Entry,TEXT("SPFollowBody"));
        SP_REQUIRE(ViewField && BodyField,"accessory binding fields");
        auto* Fixture=DuplicateObject<USkeletalMesh>(Mesh,GetTransientPackage(),
            FName(*FString::Printf(TEXT("SPFollowTest%d"),++Number)));
        Fixture->SetPostProcessAnimBlueprint(Entry);Fixture->SetFlags(RF_Transient);
        auto* Other=W->SpawnActor<AActor>();
        auto Make=[&](AActor* Actor){
            auto* C=NewObject<USkeletalMeshComponent>(Actor);
            C->SetSkeletalMeshAsset(Fixture);C->SetAnimationMode(EAnimationMode::AnimationSingleNode);
            C->RegisterComponent();return C;
        };
        auto* Carrier=Make(Other);
        auto* Anim=Carrier->GetPostProcessInstance();
        SP_REQUIRE(Anim && Anim->GetClass()==Entry && Anim->GetLinkedInputPoseNode(),"accessory receives input pose");
        auto Bound=[&](){return BodyField->GetObjectPropertyValue_InContainer(Anim);};
        auto View=[&](){return Cast<UUserWidget>(ViewField->GetObjectPropertyValue_InContainer(Anim));};
        Pump(8);
        SP_REQUIRE(!Bound() && !View() && Overlay->GetChildren()->Num()==0,
                   "no unrelated world target when accessory has no leader");
        Carrier->SetLeaderPoseComponent(Target);
        Anim=Carrier->GetPostProcessInstance();
        SP_REQUIRE(Anim && Anim->GetClass()==Entry,"accessory remains initialized on a pose leader");
        Pump(24);
        SP_REQUIRE(Bound()==Target && View() && View()->IsInViewport(),"pose leader starts UI without body host or animation updates");
        auto* UI=View();
        auto* Field=FindFProperty<FObjectPropertyBase>(UI->GetClass(),TEXT("TargetMesh"));
        SP_REQUIRE(Field && Field->GetObjectPropertyValue_InContainer(UI)==Target &&
                   Overlay->GetChildren()->Num()==1,"one widget receives the body instead of the accessory");
        auto* Border=Cast<UBorder>(UI->GetWidgetFromName(TEXT("CloakPanel")));
        SP_REQUIRE(Border,"panel root");
        auto Frame=[&](){Pump(1);UI->Tick(FGeometry(),1.f/60.f);};
        auto Key=[&](const FString& Name,bool Down){
            SimInput->SetTestKey(EKeys::LeftAlt,Down && SPHasMod(Name,TEXT("Alt")));
            SimInput->SetTestKey(EKeys::LeftControl,Down && SPHasMod(Name,TEXT("Ctrl")));
            SimInput->SetTestKey(EKeys::LeftShift,Down && SPHasMod(Name,TEXT("Shift")));
            SimInput->SetTestKey(FKey(*SPPhysical(Name)),Down);
            Frame();
        };
        for(int I=0;I<6;++I)Frame();
        Key(Config.PanelKey,true);Key(Config.PanelKey,true);Key(Config.PanelKey,false);
        SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"accessory panel opens once on held key");
        Key(Config.PanelKey,true);Key(Config.PanelKey,false);
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"accessory panel closes and restores cursor");
        const auto* Switch=Config.Controls.FindByPredicate([&](const auto& C){
            return C.Route==Config.Local && !C.Palette() && C.Parents.IsEmpty();
        });
        if(Switch){
            auto* Choice=FindFProperty<FIntProperty>(UI->GetClass(),Switch->Hidden);
            auto* Hidden=FindFProperty<FBoolProperty>(UI->GetClass(),Switch->Hidden);
            SP_REQUIRE(Choice || Hidden,"follower control state");
            auto Read=[&](){return Choice?Choice->GetPropertyValue_InContainer(UI):int(Hidden->GetPropertyValue_InContainer(UI));};
            const int32 Count=Choice?Switch->Count():2;
            for(int I=0;I<Count;++I){
                const int32 Before=Read();
                Key(Switch->Key,true);Key(Switch->Key,true);Key(Switch->Key,false);
                SP_REQUIRE(Read()==(Before+1)%Count,"single input edge on the resolved body");
                for(const auto& Rule:Config.Routes[Config.Local].Visibility){
                    const int32 Slot=Rule.Key;
                    const int32 Last=Target->GetNumLODs()-1;
                    const bool Shown=Target->IsMaterialSectionShown(Slot,0);
                    Target->ShowMaterialSection(Slot,Slot,!Shown,Last);
                    for(int F=0;F<16 && Target->IsMaterialSectionShown(Slot,Last)!=Shown;++F)Frame();
                    SP_REQUIRE(Target->IsMaterialSectionShown(Slot,Last)==Shown,"follower restores reset sections while UI is closed");
                }
            }
        }
        Carrier->SetLeaderPoseComponent(nullptr);
        Carrier->UnregisterComponent();Other->Destroy();
        Carrier=Make(Owner);Anim=Carrier->GetPostProcessInstance();
        SP_REQUIRE(Anim && Anim->GetClass()==Entry,"same-actor entry loads");
        Pump(12);
        SP_REQUIRE(Bound()==Target && View()==UI && Overlay->GetChildren()->Num()==1,"same actor without leader reuses widget");
        Mesh->SetPostProcessAnimBlueprint(Host);Target->InitAnim(true);
        Target->TickAnimation(1.f/60.f,false);Target->RefreshBoneTransforms();
        Pump(12);
        SP_REQUIRE(Target->GetPostProcessInstance() && Target->GetPostProcessInstance()->GetClass()==Host &&
            !Bound() && !View() && Overlay->GetChildren()->Num()==1,"primary host takes over without another panel");
        Key(Config.PanelKey,true);Key(Config.PanelKey,true);Key(Config.PanelKey,false);
        SP_REQUIRE(Border->IsVisible() && Overlay->GetChildren()->Num()==1,"held panel key still toggles once with both entries");
        Key(Config.PanelKey,true);Key(Config.PanelKey,false);
        UI->RemoveFromParent();Carrier->UnregisterComponent();
        Mesh->SetPostProcessAnimBlueprint(Native);Target->InitAnim(true);
    }
    Target->UnregisterComponent();
    Player->ViewportClient=nullptr;Context.GameViewport=nullptr;
    PC->Player=nullptr;Player->PlayerController=nullptr;
    GEngine->DestroyWorldContext(W);W->DestroyWorld(false);
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY FOLLOW DONE"));
    return 0;
}
